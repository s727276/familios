// FamiliOS dashboard: accessible form, mode switch, file build, NanoMDM setup,
// enrolled phone list, Wi-Fi phone controls, remote (PIN-gated) phone view and
// PIN settings on the Mac.

import { buildAllFiles, FILE_NAMES } from './build.js';
import { validateOrganization, validateEnrollmentUrl } from './validation.js';
import { SKIP_SETUP_PANES, SKIP_SETUP_KEYS } from './skipsetup.js';
import { RESTRICTIONS, RESTRICTION_IDS } from './restrictions.js';
import { validateTunnelUrl, enrollmentUrlFromTunnel, NO_PUSH_TOPIC_NOTE } from './nanomdm.js';

const STORAGE_KEY = 'familios.settings.v1';
const DEFAULT_ORG_NAME = "Andrew's iPhone";

const $ = (id) => document.getElementById(id);

const modeWifi = $('mode-wifi');
const modeNanoMdm = $('mode-nanomdm');
const orgNameInput = $('org-name');
const orgNameError = $('org-name-error');
const orgEmailInput = $('org-email');
const orgEmailError = $('org-email-error');
const orgPhoneInput = $('org-phone');
const orgAddressInput = $('org-address');

const wifiPanel = $('wifi-panel');
const helperStatus = $('helper-status');
const wifiUrlInput = $('wifi-enrollment-url');
const wifiUrlError = $('wifi-url-error');

const nanomdmPanel = $('nanomdm-panel');
const nanomdmOverallStatus = $('nanomdm-overall-status');
const nanomdmPathInput = $('nanomdm-path');
const scepserverPathInput = $('scepserver-path');
const nanomdmInstallBtn = $('nanomdm-install');
const nanomdmStartBtn = $('nanomdm-start');
const nanomdmStopBtn = $('nanomdm-stop');
const nanomdmProgramsStatus = $('nanomdm-programs-status');
const nanomdmMakeCsrBtn = $('nanomdm-make-csr');
const nanomdmCsrStatus = $('nanomdm-csr-status');
const nanomdmCsrDownload = $('nanomdm-csr-download');
const nanomdmPushCertFile = $('nanomdm-push-cert-file');
const nanomdmPushCertPath = $('nanomdm-push-cert-path');
const nanomdmPushKeyFile = $('nanomdm-push-key-file');
const nanomdmPushKeyPath = $('nanomdm-push-key-path');
const nanomdmUploadPushBtn = $('nanomdm-upload-push');
const nanomdmPushStatus = $('nanomdm-push-status');
const nanomdmTunnelInput = $('nanomdm-tunnel-url');
const nanomdmTunnelError = $('nanomdm-tunnel-error');
const nanomdmSaveTunnelBtn = $('nanomdm-save-tunnel');
const nanomdmCheckTunnelBtn = $('nanomdm-check-tunnel');
const nanomdmTunnelStatus = $('nanomdm-tunnel-status');
const nanomdmLog = $('nanomdm-log');

const nanomdmManageSection = $('nanomdm-manage-section');
const nanomdmSuperviseConfirm = $('nanomdm-supervise-confirm');
const nanomdmSuperviseBtn = $('nanomdm-supervise');
const nanomdmSuperviseOnlyBtn = $('nanomdm-supervise-only');
const nanomdmSuperviseStatus = $('nanomdm-supervise-status');
const nanomdmRefreshBtn = $('nanomdm-refresh');
const nanomdmDevicesStatus = $('nanomdm-devices-status');
const nanomdmDeviceList = $('nanomdm-device-list');

const remoteBanner = $('remote-banner');
const remoteView = $('remote-view');
const remoteServerStatus = $('remote-server-status');
const remoteRefreshBtn = $('remote-refresh');
const remoteSignOutBtn = $('remote-signout');
const remoteDevicesStatus = $('remote-devices-status');
const remoteDeviceList = $('remote-device-list');
const remoteLog = $('remote-log');

const skipFields = $('skip-fields');
const skipAllBtn = $('skip-all');
const skipNoneBtn = $('skip-none');
const restrictFields = $('restrict-fields');

const buildBtn = $('build');
const buildError = $('build-error');
const buildLog = $('build-log');
const results = $('results');
const downloadCloud = $('download-cloud');
const downloadEnrollment = $('download-enrollment');
const downloadRestrictions = $('download-restrictions');
const itemEnrollment = $('item-enrollment');
const itemRestrictions = $('item-restrictions');
const previewCloud = $('preview-cloud');
const previewEnrollment = $('preview-enrollment');
const previewEnrollmentField = $('preview-enrollment-field');
const previewRestrictions = $('preview-restrictions');
const previewRestrictionsField = $('preview-restrictions-field');

const phoneSection = $('phone-section');
const phoneBridgeStatus = $('phone-bridge-status');
const phoneCheckBtn = $('phone-check');
const phoneProfilesBtn = $('phone-profiles');
const phoneInstallBtn = $('phone-install');
const phoneLog = $('phone-log');

const settingsSection = $('settings-section');
const pinStatus = $('pin-status');
const pinCurrent = $('pin-current');
const pinNew = $('pin-new');
const pinConfirm = $('pin-confirm');
const pinError = $('pin-error');
const pinSaveBtn = $('pin-save');
const pinRemoveBtn = $('pin-remove');

const LOCAL_SECTIONS = [
  $('mode-section'), $('org-section'), $('enroll-section'), $('skip-section'),
  $('restrict-section'), $('build-section'), phoneSection, nanomdmManageSection,
  settingsSection, $('notes-section'),
];
const leadEl = document.querySelector('.lead');

let settings = loadSettings();
let helperInfo = null;
let nanomdmInfo = null;
let lastBuild = null;
let busy = false;
let phoneBusy = false;
let nanomdmBusy = false;
let isRemote = false;
let pushCertFileText = '';
let pushKeyFileText = '';
let redirecting = false;
const objectUrls = {};

// ---------- small helpers ----------

function loadSettings() {
  const fallback = {
    mode: 'wifi',
    organizationName: DEFAULT_ORG_NAME,
    organizationEmail: '',
    organizationPhone: '',
    organizationAddress: '',
    wifiEnrollmentUrl: '',
    nanomdmTunnelUrl: '',
    skipSetup: [...SKIP_SETUP_KEYS],
    restrictions: [],
  };
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return fallback;
    const saved = JSON.parse(raw);
    if (!saved || typeof saved !== 'object') return fallback;
    const savedMode = saved.mode === 'nanomdm' || saved.mode === 'anywhere' ? 'nanomdm' : 'wifi';
    return {
      mode: savedMode,
      organizationName: typeof saved.organizationName === 'string' ? saved.organizationName : DEFAULT_ORG_NAME,
      organizationEmail: typeof saved.organizationEmail === 'string' ? saved.organizationEmail : '',
      organizationPhone: typeof saved.organizationPhone === 'string' ? saved.organizationPhone : '',
      organizationAddress: typeof saved.organizationAddress === 'string' ? saved.organizationAddress : '',
      wifiEnrollmentUrl: typeof saved.wifiEnrollmentUrl === 'string' ? saved.wifiEnrollmentUrl : '',
      nanomdmTunnelUrl: typeof saved.nanomdmTunnelUrl === 'string' ? saved.nanomdmTunnelUrl : '',
      skipSetup: Array.isArray(saved.skipSetup)
        ? saved.skipSetup.filter((key) => SKIP_SETUP_KEYS.includes(key))
        : [...SKIP_SETUP_KEYS],
      restrictions: Array.isArray(saved.restrictions)
        ? saved.restrictions.filter((id) => RESTRICTION_IDS.includes(id))
        : [],
    };
  } catch {
    return fallback;
  }
}

function saveSettings() {
  if (isRemote) return;
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(settings));
  } catch {
    // Private browsing can block storage. The page still works.
  }
}

function getMode() {
  return modeNanoMdm.checked ? 'nanomdm' : 'wifi';
}

function clearElement(el) {
  el.textContent = '';
}

function logTo(el, line) {
  const row = document.createElement('div');
  row.className = 'log-line' + (String(line).startsWith('ERROR:') ? ' error-line' : '');
  row.textContent = line;
  el.appendChild(row);
  el.scrollTop = el.scrollHeight;
}

function setFieldError(input, errorEl, message) {
  errorEl.textContent = message || '';
  input.setAttribute('aria-invalid', message ? 'true' : 'false');
}

function makeId(prefix, key) {
  return `${prefix}-${String(key).replace(/[^A-Za-z0-9_-]/g, '_')}`;
}

function formatTime(value) {
  if (!value) return '';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString();
}

function deviceTargets() {
  return isRemote
    ? { list: remoteDeviceList, status: remoteDevicesStatus, log: remoteLog }
    : { list: nanomdmDeviceList, status: nanomdmDevicesStatus, log: nanomdmLog };
}

async function requestJson(path, body) {
  const options = { cache: 'no-store', headers: { 'X-FamiliOS-Client': 'dashboard' } };
  if (body !== undefined) {
    options.method = 'POST';
    options.headers = { ...options.headers, 'Content-Type': 'application/json' };
    options.body = JSON.stringify(body);
  }
  try {
    const response = await fetch(path, options);
    let result;
    try {
      result = await response.json();
    } catch {
      result = { ok: false, message: `The Mac helper answered with status ${response.status} and no readable text.` };
    }
    if (typeof result !== 'object' || result === null) {
      result = { ok: false, message: `The Mac helper answered with status ${response.status} and an unexpected answer.` };
    }
    if (response.status === 401 && result.needsPin) {
      // The remote session ended. Reload: the helper shows the PIN page again.
      if (!redirecting) {
        redirecting = true;
        window.location.href = '/';
      }
    }
    return result;
  } catch (error) {
    return { ok: false, message: `The Mac helper could not be reached: ${error?.message || error}` };
  }
}

// ---------- build the form lists ----------

function buildSkipList() {
  const fragment = document.createDocumentFragment();
  for (const pane of SKIP_SETUP_PANES) {
    const inputId = makeId('skip', pane.key);
    const hintId = `${inputId}-hint`;
    const row = document.createElement('div');
    row.className = 'check';

    const input = document.createElement('input');
    input.type = 'checkbox';
    input.id = inputId;
    input.value = pane.key;
    input.dataset.skip = pane.key;
    input.setAttribute('aria-describedby', hintId);
    input.checked = settings.skipSetup.includes(pane.key);

    const label = document.createElement('label');
    label.htmlFor = inputId;
    label.textContent = pane.label;

    const hint = document.createElement('span');
    hint.className = 'hint';
    hint.id = hintId;
    hint.textContent = pane.hint;

    row.append(input, label, hint);
    fragment.appendChild(row);
  }
  skipFields.appendChild(fragment);
}

function buildRestrictionList() {
  const fragment = document.createDocumentFragment();
  for (const restriction of RESTRICTIONS) {
    const inputId = makeId('restrict', restriction.id);
    const hintId = `${inputId}-hint`;
    const row = document.createElement('div');
    row.className = 'check';

    const input = document.createElement('input');
    input.type = 'checkbox';
    input.id = inputId;
    input.value = restriction.id;
    input.dataset.restriction = restriction.id;
    input.setAttribute('aria-describedby', hintId);
    input.checked = settings.restrictions.includes(restriction.id);

    const label = document.createElement('label');
    label.htmlFor = inputId;
    label.textContent = restriction.label;

    const hint = document.createElement('span');
    hint.className = 'hint';
    hint.id = hintId;
    hint.textContent = restriction.hint;

    row.append(input, label, hint);
    fragment.appendChild(row);
  }
  restrictFields.appendChild(fragment);
}

// ---------- mode and helper ----------

function applyMode() {
  if (isRemote) {
    for (const section of LOCAL_SECTIONS) {
      if (section) section.hidden = true;
    }
    if (leadEl) leadEl.hidden = true;
    if (remoteBanner) remoteBanner.hidden = false;
    if (remoteView) remoteView.hidden = false;
    document.body.classList.add('is-remote');
    updateNanoMdmButtons();
    return;
  }
  document.body.classList.remove('is-remote');
  if (remoteBanner) remoteBanner.hidden = true;
  if (remoteView) remoteView.hidden = true;
  if (leadEl) leadEl.hidden = false;
  for (const section of LOCAL_SECTIONS) {
    if (section) section.hidden = false;
  }
  const mode = getMode();
  wifiPanel.hidden = mode !== 'wifi';
  nanomdmPanel.hidden = mode !== 'nanomdm';
  nanomdmManageSection.hidden = mode !== 'nanomdm';
  phoneSection.hidden = !(mode === 'wifi' && helperInfo);
  updatePhoneControls();
  updateNanoMdmButtons();
  saveSettings();
}

function setHelperStatus(text) {
  helperStatus.textContent = text;
}

async function loadHelperInfo() {
  try {
    const response = await fetch('/api/info', { cache: 'no-store' });
    if (!response.ok) throw new Error(`The helper answered with status ${response.status}.`);
    const info = await response.json();
    if (!info || info.ok !== true) throw new Error('The helper sent a bad answer.');
    helperInfo = info;
    if (!wifiUrlInput.value.trim()) wifiUrlInput.value = info.enrollmentUrl;
    if (String(info.lanIp).startsWith('127.')) {
      setHelperStatus(
        'The Mac helper is running, but this Mac has no Wi-Fi network address. Connect the Mac to Wi-Fi, then reload this page, so the iPhone can reach the helper.'
      );
    } else {
      setHelperStatus(
        `The Mac helper is running. The iPhone can reach it at ${info.lanBaseUrl}. ` +
        'The enrollment URL field was filled in for you. Keep the helper running while the iPhone sets up.'
      );
    }
    if (info.phoneBridgeAvailable === false) {
      phoneBridgeStatus.textContent = 'The phone controls are not available because the helper could not load the phone bridge.';
    } else {
      phoneBridgeStatus.textContent = 'The helper is ready to talk to the phone.';
    }
  } catch {
    helperInfo = null;
    setHelperStatus(
      'The Mac helper is not running on this page. Start it on the Mac: open Terminal, go to the familios folder, and run python3 server.py. Then reload this page. You can still paste the helper URL into the field above by hand.'
    );
    phoneBridgeStatus.textContent = '';
  }
  applyMode();
  if (getMode() === 'nanomdm') refreshNanoMdmStatus();
}

function updatePhoneControls() {
  const enabled = Boolean(helperInfo) && !isRemote && getMode() === 'wifi' && !phoneBusy;
  phoneCheckBtn.disabled = !enabled;
  phoneProfilesBtn.disabled = !enabled;
  phoneInstallBtn.disabled = !enabled;
}

function updateNanoMdmButtons() {
  if (isRemote) {
    remoteRefreshBtn.disabled = nanomdmBusy;
    return;
  }
  const modeOk = getMode() === 'nanomdm';
  const hasHelper = Boolean(helperInfo) && modeOk;
  const installed = Boolean(nanomdmInfo && nanomdmInfo.installed);
  const running = Boolean(nanomdmInfo && nanomdmInfo.running);
  nanomdmInstallBtn.disabled = nanomdmBusy || !hasHelper;
  nanomdmStartBtn.disabled = nanomdmBusy || !hasHelper || !installed || running;
  nanomdmStopBtn.disabled = nanomdmBusy || !hasHelper || !(nanomdmInfo && (nanomdmInfo.nanomdmRunning || nanomdmInfo.scepRunning));
  nanomdmMakeCsrBtn.disabled = nanomdmBusy || !hasHelper;
  nanomdmUploadPushBtn.disabled = nanomdmBusy || !hasHelper || !running;
  nanomdmSaveTunnelBtn.disabled = nanomdmBusy || !hasHelper;
  nanomdmCheckTunnelBtn.disabled = nanomdmBusy || !hasHelper;
  nanomdmRefreshBtn.disabled = nanomdmBusy || !hasHelper;
  nanomdmSuperviseBtn.disabled = nanomdmBusy || !hasHelper;
  nanomdmSuperviseOnlyBtn.disabled = nanomdmBusy || !hasHelper;
}

// ---------- NanoMDM status and phone list ----------

function remoteServerText(info) {
  if (!info) {
    return 'The Mac helper could not be reached. The Mac must stay on and online, and the dashboard tunnel must be running. Reload this page to try again.';
  }
  const parts = [];
  if (info.running) parts.push('NanoMDM is running on the Mac.');
  else if (info.installed) parts.push('NanoMDM is installed on the Mac but it is not running. Start NanoMDM on the Mac.');
  else parts.push('NanoMDM is not installed on the Mac yet. Set it up on the Mac first.');
  if (info.tunnelUrl) parts.push(`The enrollment address is ${info.enrollmentUrl}.`);
  else parts.push('No tunnel address is saved on the Mac yet. Save it on the Mac first.');
  if (info.topic && info.topicLocal) {
    parts.push('The Mac has no Apple push certificate. It uses a local placeholder push topic. Instant push is off.');
  } else if (info.topic) {
    parts.push('The Mac has the Apple push certificate.');
  } else {
    parts.push('The Mac does not have the Apple push certificate yet.');
  }
  if (info.restrictionsReady) parts.push('A restrictions profile is ready on the Mac. You can install it on your iPhone below.');
  else parts.push('No restrictions profile is ready on the Mac yet. Build it on the Mac first, then install it here.');
  parts.push('The Mac must stay on and online. The managed iPhone only needs internet.');
  return parts.join(' ');
}

function renderNanoMdm() {
  const info = nanomdmInfo;

  if (isRemote) {
    remoteServerStatus.textContent = remoteServerText(info);
    renderDevices(info && Array.isArray(info.devices) ? info.devices : [], deviceTargets());
    updateNanoMdmButtons();
    return;
  }

  if (!info) {
    nanomdmOverallStatus.textContent =
      'The Mac helper is not running on this page. Start it on the Mac: open Terminal, go to the familios folder, and run python3 server.py. Then reload this page. NanoMDM mode needs the Mac helper.';
    nanomdmProgramsStatus.textContent = '';
    nanomdmCsrDownload.hidden = true;
    clearElement(nanomdmDeviceList);
    nanomdmDevicesStatus.textContent = '';
    updateNanoMdmButtons();
    return;
  }

  const proxyTarget = info.proxyTarget || 'http://127.0.0.1:19100';
  if (info.running) {
    let line = `NanoMDM is running on this Mac. The tunnel must point to ${proxyTarget}.`;
    if (info.tunnelUrl) line += ` The tunnel address is ${info.tunnelUrl}.`;
    if (info.topic && info.topicLocal) {
      line += ` The push topic is ${info.topic}. It is a local placeholder topic with no Apple push. ${NO_PUSH_TOPIC_NOTE}`;
    } else if (info.topic) {
      line += ` The push topic is ${info.topic}.`;
    }
    nanomdmOverallStatus.textContent = line;
  } else if (info.installed) {
    nanomdmOverallStatus.textContent =
      `NanoMDM programs are installed, but NanoMDM is not running. Select Start NanoMDM (step 1). The tunnel must point to ${proxyTarget}.`;
  } else {
    nanomdmOverallStatus.textContent =
      'NanoMDM programs are not installed yet. Select Install NanoMDM programs (step 1).';
  }

  const parts = [];
  if (info.installed) parts.push('The NanoMDM and SCEP programs are installed.');
  if (info.running) parts.push('NanoMDM and the SCEP server are running.');
  else if (info.nanomdmRunning || info.scepRunning) parts.push('Only part of NanoMDM is running. Select Stop NanoMDM, then Start NanoMDM.');
  if (info.topic && info.topicLocal) {
    parts.push(
      `NanoMDM has no push certificate yet. The push topic is ${info.topic}. ` +
      'This is a local placeholder topic with no Apple push. ' + NO_PUSH_TOPIC_NOTE
    );
  } else if (info.topic) {
    let push = `NanoMDM has the push certificate. The push topic is ${info.topic}.`;
    if (info.pushNotAfter) push += ` It expires on ${info.pushNotAfter}.`;
    parts.push(push);
  } else {
    parts.push('NanoMDM has no push topic yet. Start NanoMDM so it makes a local placeholder topic.');
  }
  nanomdmProgramsStatus.textContent = parts.join(' ');

  if (info.csrAvailable) {
    nanomdmCsrDownload.hidden = false;
    nanomdmCsrDownload.href = '/api/nanomdm/push/csr';
    nanomdmCsrStatus.textContent =
      `The private key is at ${info.keyPath}. The CSR is at ${info.csrPath}. ` +
      'Download the CSR, upload it at identity.apple.com/pushcert, then give the certificate file and the key file to NanoMDM below.';
  } else {
    nanomdmCsrDownload.hidden = true;
    if (!nanomdmCsrStatus.dataset.action) nanomdmCsrStatus.textContent = '';
  }

  if (!nanomdmTunnelInput.value.trim() && info.tunnelUrl) nanomdmTunnelInput.value = info.tunnelUrl;
  if (info.tunnelUrl && !nanomdmTunnelStatus.dataset.action) {
    nanomdmTunnelStatus.textContent = `Saved tunnel address: ${info.tunnelUrl}.`;
  }

  renderDevices(info.devices || [], deviceTargets());
  updateNanoMdmButtons();
}

function renderDevices(devices, targets) {
  clearElement(targets.list);
  if (!devices.length) {
    if (isRemote) {
      targets.status.textContent = nanomdmInfo && nanomdmInfo.running
        ? 'No iPhone has enrolled yet. After the iPhone is supervised on the Mac and downloads the enrollment profile, it shows up here.'
        : 'No iPhone has enrolled yet. Start NanoMDM on the Mac first. After the iPhone enrolls, it shows up here.';
    } else {
      targets.status.textContent = nanomdmInfo && nanomdmInfo.running
        ? 'No iPhone has enrolled yet. After you supervise the iPhone and it downloads the enrollment profile, it shows up here.'
        : 'No iPhone has enrolled yet. Start NanoMDM first. After the iPhone enrolls, it shows up here.';
    }
    return;
  }
  targets.status.textContent = `${devices.length} phone${devices.length === 1 ? '' : 's'} enrolled.`;

  for (const device of devices) {
    const item = document.createElement('li');
    item.className = 'device';

    const title = document.createElement('div');
    title.className = 'device-name';
    title.textContent = device.name || 'Enrolled iPhone';
    item.appendChild(title);

    const idLine = document.createElement('div');
    idLine.textContent = device.udid ? `UDID: ${device.udid}` : `Enrollment ID: ${device.id}`;
    item.appendChild(idLine);

    const facts = [];
    if (device.model) facts.push(device.model);
    if (device.osVersion) facts.push(`iOS ${device.osVersion}`);
    if (device.serialNumber) facts.push(`serial ${device.serialNumber}`);
    if (facts.length) {
      const modelLine = document.createElement('div');
      modelLine.textContent = facts.join(', ');
      item.appendChild(modelLine);
    }

    const stateParts = [];
    if (device.lastEvent) stateParts.push(`Last contact: ${device.lastEvent.replace('mdm.', '')}`);
    if (device.lastStatus) stateParts.push(`status ${device.lastStatus}`);
    if (device.lastSeen) stateParts.push(formatTime(device.lastSeen));
    if (typeof device.profileCount === 'number') stateParts.push(`${device.profileCount} configuration profile${device.profileCount === 1 ? '' : 's'}`);
    if (device.lastCommand) stateParts.push(`last command: ${device.lastCommand}`);
    if (device.checkedOut) stateParts.push('checked out of MDM');
    if (stateParts.length) {
      const stateLine = document.createElement('div');
      stateLine.className = 'hint';
      stateLine.textContent = stateParts.join('; ') + '.';
      item.appendChild(stateLine);
    }

    const buttons = document.createElement('div');
    buttons.className = 'buttons';

    const infoBtn = document.createElement('button');
    infoBtn.type = 'button';
    infoBtn.className = 'secondary small';
    infoBtn.textContent = 'Refresh phone info';
    infoBtn.setAttribute('aria-label', `Refresh phone info for ${device.name || device.udid || device.id}`);
    infoBtn.addEventListener('click', () => handleDeviceCommand(device.id, 'DeviceInformation'));

    const profilesBtn = document.createElement('button');
    profilesBtn.type = 'button';
    profilesBtn.className = 'secondary small';
    profilesBtn.textContent = 'List profiles on iPhone';
    profilesBtn.setAttribute('aria-label', `List profiles on ${device.name || device.udid || device.id}`);
    profilesBtn.addEventListener('click', () => handleDeviceCommand(device.id, 'ProfileList'));

    const installBtn = document.createElement('button');
    installBtn.type = 'button';
    installBtn.className = 'small';
    installBtn.textContent = 'Install restrictions profile';
    installBtn.setAttribute('aria-label', `Install restrictions profile on ${device.name || device.udid || device.id}`);
    installBtn.addEventListener('click', () => handleInstallRestrictions(device.id));

    buttons.append(infoBtn, profilesBtn, installBtn);
    item.appendChild(buttons);
    targets.list.appendChild(item);
  }
}

async function refreshNanoMdmStatus() {
  const result = await requestJson('/api/nanomdm/status');
  if (!result.ok) {
    nanomdmInfo = null;
    renderNanoMdm();
    return;
  }
  nanomdmInfo = result;
  renderNanoMdm();
}

function applyNanoMdmResult(result) {
  if (result && result.status && typeof result.status === 'object') {
    nanomdmInfo = { ok: true, ...result.status };
    renderNanoMdm();
  }
}

async function runNanoMdmAction(path, body, { before, after } = {}) {
  if (nanomdmBusy) return null;
  nanomdmBusy = true;
  updateNanoMdmButtons();
  const logEl = deviceTargets().log;
  try {
    if (before) logTo(logEl, before);
    const result = await requestJson(path, body ?? {});
    applyNanoMdmResult(result);
    if (!result.ok) {
      logTo(logEl, `ERROR: ${result.message}`);
      if (after) after(result);
      return result;
    }
    logTo(logEl, result.message || 'Done.');
    if (after) after(result);
    return result;
  } finally {
    nanomdmBusy = false;
    updateNanoMdmButtons();
  }
}

async function handleNanoMdmInstall() {
  const body = {};
  if (nanomdmPathInput.value.trim()) body.nanomdmPath = nanomdmPathInput.value.trim();
  if (scepserverPathInput.value.trim()) body.scepserverPath = scepserverPathInput.value.trim();
  const result = await runNanoMdmAction('/api/nanomdm/install', body, {
    before: 'Installing the NanoMDM and SCEP programs. This downloads from GitHub and can take a minute.',
  });
  if (result && result.ok) {
    nanomdmProgramsStatus.textContent = result.message || 'The programs are installed.';
  } else if (result) {
    nanomdmProgramsStatus.textContent = `ERROR: ${result.message}`;
  }
}

async function handleNanoMdmStart() {
  const result = await runNanoMdmAction('/api/nanomdm/start', {}, {
    before: 'Starting NanoMDM and the SCEP server on this Mac.',
  });
  if (result && result.ok) {
    nanomdmProgramsStatus.textContent = result.message || 'NanoMDM is running.';
  } else if (result) {
    nanomdmProgramsStatus.textContent = `ERROR: ${result.message}`;
  }
}

async function handleNanoMdmStop() {
  const result = await runNanoMdmAction('/api/nanomdm/stop', {}, {
    before: 'Stopping NanoMDM and the SCEP server.',
  });
  if (result && result.ok) {
    nanomdmProgramsStatus.textContent = result.message || 'NanoMDM is stopped.';
  }
}

async function handleMakeCsr() {
  delete nanomdmCsrStatus.dataset.action;
  const result = await runNanoMdmAction('/api/nanomdm/push/make-csr', {}, {
    before: 'Making a new private key and certificate request (CSR) with openssl.',
  });
  if (!result) return;
  if (result.ok) {
    nanomdmCsrStatus.dataset.action = '1';
    nanomdmCsrStatus.textContent = result.message || 'The key and CSR are ready.';
    nanomdmCsrDownload.hidden = false;
    nanomdmCsrDownload.href = '/api/nanomdm/push/csr';
  } else {
    nanomdmCsrStatus.dataset.action = '1';
    nanomdmCsrStatus.textContent = `ERROR: ${result.message}`;
    nanomdmCsrDownload.hidden = true;
  }
}

async function handleUploadPush() {
  const certPath = nanomdmPushCertPath.value.trim();
  const keyPath = nanomdmPushKeyPath.value.trim();
  const body = {};
  if (pushCertFileText) body.certPem = pushCertFileText;
  else if (certPath) body.certPath = certPath;
  if (pushKeyFileText) body.keyPem = pushKeyFileText;
  else if (keyPath) body.keyPath = keyPath;
  if (!body.certPem && !body.certPath) {
    nanomdmPushStatus.textContent = 'ERROR: Choose the push certificate file, or type the path of the push certificate file on this Mac.';
    logTo(nanomdmLog, 'ERROR: Choose the push certificate file, or type the path of the push certificate file on this Mac.');
    nanomdmPushCertFile.focus();
    return;
  }
  if (!body.keyPem && !body.keyPath) {
    nanomdmPushStatus.textContent = 'ERROR: Choose the private key file, or type the path of the private key file on this Mac.';
    logTo(nanomdmLog, 'ERROR: Choose the private key file, or type the path of the private key file on this Mac.');
    nanomdmPushKeyFile.focus();
    return;
  }
  const result = await runNanoMdmAction('/api/nanomdm/push/upload', body, {
    before: 'Giving the push certificate and private key to NanoMDM.',
  });
  if (!result) return;
  nanomdmPushStatus.textContent = result.ok
    ? `${result.message} Select Build files in Step 6 to put the push topic in the enrollment profile.`
    : `ERROR: ${result.message}`;
}

async function handleSaveTunnel() {
  const check = validateTunnelUrl(nanomdmTunnelInput.value);
  if (!check.ok) {
    setFieldError(nanomdmTunnelInput, nanomdmTunnelError, check.error);
    logTo(nanomdmLog, `ERROR: ${check.error}`);
    nanomdmTunnelStatus.textContent = `ERROR: ${check.error}`;
    nanomdmTunnelInput.focus();
    return;
  }
  setFieldError(nanomdmTunnelInput, nanomdmTunnelError, '');
  nanomdmTunnelInput.value = check.url;
  settings.nanomdmTunnelUrl = check.url;
  saveSettings();
  delete nanomdmTunnelStatus.dataset.action;
  const result = await runNanoMdmAction('/api/nanomdm/tunnel', { tunnelUrl: check.url, check: true }, {
    before: `Saving the tunnel address ${check.url} and checking it.`,
  });
  if (!result) return;
  nanomdmTunnelStatus.dataset.action = '1';
  nanomdmTunnelStatus.textContent = result.ok ? result.message : `ERROR: ${result.message}`;
}

async function handleDeviceCommand(deviceId, requestType) {
  const path = `/api/nanomdm/devices/${encodeURIComponent(deviceId)}/command`;
  const result = await runNanoMdmAction(path, { requestType });
  if (result && !result.ok) deviceTargets().status.textContent = `ERROR: ${result.message}`;
}

async function handleInstallRestrictions(deviceId) {
  const path = `/api/nanomdm/devices/${encodeURIComponent(deviceId)}/install-profile`;
  const result = await runNanoMdmAction(path, {});
  if (result && !result.ok) deviceTargets().status.textContent = `ERROR: ${result.message}`;
}

async function handleSupervise(superviseOnly = false) {
  if (nanomdmBusy) return;
  nanomdmBusy = true;
  updateNanoMdmButtons();
  const startText = superviseOnly
    ? 'Sending the supervision setting only. This skips the backup and the restore.'
    : 'Running the USB supervision step on this Mac. This can take a few minutes.';
  nanomdmSuperviseStatus.textContent = startText;
  logTo(nanomdmLog, `${startText} Keep the iPhone connected by USB.`);
  try {
    const confirm = Boolean(nanomdmSuperviseConfirm && nanomdmSuperviseConfirm.checked);
    const result = await requestJson('/api/phone/supervise', { confirm, superviseOnly });
    const lines = Array.isArray(result.lines) ? result.lines : [];
    if (lines.length) {
      for (const line of lines) logTo(nanomdmLog, line);
    } else if (result.message) {
      logTo(nanomdmLog, result.ok ? result.message : `ERROR: ${result.message}`);
    }
    const lastLine = lines.length ? lines[lines.length - 1] : '';
    if (result.ok) {
      nanomdmSuperviseStatus.textContent = lastLine || result.message || 'Supervision is ON.';
      if (nanomdmSuperviseConfirm) nanomdmSuperviseConfirm.checked = false;
      refreshNanoMdmStatus();
    } else if (result.status === 'action_needed') {
      nanomdmSuperviseStatus.textContent = lastLine || result.message;
      if (nanomdmSuperviseConfirm) nanomdmSuperviseConfirm.focus();
    } else {
      nanomdmSuperviseStatus.textContent = lastLine || `ERROR: ${result.message}`;
    }
  } finally {
    nanomdmBusy = false;
    updateNanoMdmButtons();
  }
}

async function handleRemoteRefresh() {
  if (nanomdmBusy) return;
  logTo(remoteLog, 'Refreshing the phone list.');
  await refreshNanoMdmStatus();
  logTo(remoteLog, 'RESULT: OK. The phone list is up to date.');
}

async function handleSignOut() {
  await requestJson('/api/session/logout', {});
  window.location.href = '/';
}

// ---------- PIN settings on the Mac ----------

async function refreshPinStatus() {
  const info = await requestJson('/api/auth');
  if (!info.ok) {
    pinStatus.textContent = info.message || 'Could not read the PIN setting.';
    return;
  }
  pinStatus.textContent = info.pinConfigured
    ? 'A PIN is set. You can open this dashboard from another phone with the PIN.'
    : 'No PIN is set. Remote access from another phone is off.';
}

async function handlePinSave() {
  pinError.textContent = '';
  const current = pinCurrent.value.trim();
  const next = pinNew.value.trim();
  const confirm = pinConfirm.value.trim();
  if (!/^\d{6,12}$/.test(next)) {
    pinError.textContent = 'The PIN must be 6 to 12 digits. Use numbers only.';
    pinNew.focus();
    return;
  }
  if (next !== confirm) {
    pinError.textContent = 'The two new PIN entries are not the same. Type the same PIN in both fields.';
    pinConfirm.focus();
    return;
  }
  const result = await requestJson('/api/auth/pin', { currentPin: current, newPin: next });
  if (!result.ok) {
    pinError.textContent = result.message;
    pinCurrent.focus();
    return;
  }
  pinCurrent.value = '';
  pinNew.value = '';
  pinConfirm.value = '';
  pinStatus.textContent = `${result.message} Sessions on other phones were signed out.`;
}

async function handlePinRemove() {
  pinError.textContent = '';
  const current = pinCurrent.value.trim();
  const result = await requestJson('/api/auth/remove', { currentPin: current });
  if (!result.ok) {
    pinError.textContent = result.message;
    pinCurrent.focus();
    return;
  }
  pinCurrent.value = '';
  pinNew.value = '';
  pinConfirm.value = '';
  pinStatus.textContent = result.message;
}

// ---------- downloads ----------

function setDownload(link, filename, content) {
  const type = filename.endsWith('.mobileconfig') ? 'application/x-apple-aspen-config' : 'application/xml';
  if (objectUrls[filename]) URL.revokeObjectURL(objectUrls[filename]);
  const url = URL.createObjectURL(new Blob([content], { type }));
  objectUrls[filename] = url;
  link.href = url;
  link.download = filename;
  link.textContent = `Download ${filename}`;
}

function showResults(build) {
  results.hidden = false;

  setDownload(downloadCloud, FILE_NAMES.cloudConfiguration, build.cloudConfigurationPlist);
  previewCloud.value = build.cloudConfigurationPlist;
  downloadCloud.closest('li').hidden = false;

  if (build.enrollmentMobileconfig) {
    setDownload(downloadEnrollment, FILE_NAMES.enrollment, build.enrollmentMobileconfig);
    previewEnrollment.value = build.enrollmentMobileconfig;
    itemEnrollment.hidden = false;
    previewEnrollmentField.hidden = false;
  } else {
    itemEnrollment.hidden = true;
    previewEnrollmentField.hidden = true;
    previewEnrollment.value = '';
  }

  if (build.restrictionsMobileconfig) {
    setDownload(downloadRestrictions, FILE_NAMES.restrictions, build.restrictionsMobileconfig);
    previewRestrictions.value = build.restrictionsMobileconfig;
    itemRestrictions.hidden = false;
    previewRestrictionsField.hidden = false;
  } else {
    itemRestrictions.hidden = true;
    previewRestrictionsField.hidden = true;
    previewRestrictions.value = '';
  }
}

// ---------- build ----------

function checkedValues(selector) {
  return [...document.querySelectorAll(selector)].filter((el) => el.checked).map((el) => el.value);
}

async function handleBuild() {
  if (busy || isRemote) return;
  clearElement(buildLog);
  buildError.textContent = '';
  const mode = getMode();

  const orgCheck = validateOrganization({
    organizationName: orgNameInput.value,
    organizationEmail: orgEmailInput.value,
  });
  setFieldError(orgNameInput, orgNameError, orgCheck.errors.organizationName || '');
  setFieldError(orgEmailInput, orgEmailError, orgCheck.errors.organizationEmail || '');
  if (!orgCheck.ok) {
    const message = orgCheck.errors.organizationName || orgCheck.errors.organizationEmail;
    logTo(buildLog, `ERROR: ${message}`);
    buildError.textContent = message;
    (orgCheck.errors.organizationName ? orgNameInput : orgEmailInput).focus();
    return;
  }

  let enrollmentUrl;
  let tunnelUrl = '';
  const useHelper = mode === 'wifi' && helperInfo !== null;
  if (mode === 'nanomdm') {
    const tunnelCheck = validateTunnelUrl(nanomdmTunnelInput.value);
    if (!tunnelCheck.ok) {
      setFieldError(nanomdmTunnelInput, nanomdmTunnelError, tunnelCheck.error);
      logTo(buildLog, `ERROR: ${tunnelCheck.error}`);
      buildError.textContent = tunnelCheck.error;
      nanomdmTunnelInput.focus();
      return;
    }
    setFieldError(nanomdmTunnelInput, nanomdmTunnelError, '');
    tunnelUrl = tunnelCheck.url;
    if (!nanomdmInfo || !nanomdmInfo.topic) {
      const message = 'NanoMDM has no push topic yet. Start NanoMDM first so it makes a local placeholder topic, or give NanoMDM the Apple push certificate (Step 3, step 2).';
      logTo(buildLog, `ERROR: ${message}`);
      buildError.textContent = message;
      return;
    }
    if (!nanomdmInfo.scepChallenge) {
      const message = 'The SCEP challenge is missing. Start the Mac helper and NanoMDM first, then select Build files again.';
      logTo(buildLog, `ERROR: ${message}`);
      buildError.textContent = message;
      return;
    }
    const urlCheck = validateEnrollmentUrl(enrollmentUrlFromTunnel(tunnelUrl), 'nanomdm');
    if (!urlCheck.ok) {
      logTo(buildLog, `ERROR: ${urlCheck.error}`);
      buildError.textContent = urlCheck.error;
      return;
    }
    enrollmentUrl = urlCheck.url;
  } else if (useHelper) {
    enrollmentUrl = helperInfo.enrollmentUrl;
    wifiUrlInput.value = enrollmentUrl;
    setFieldError(wifiUrlInput, wifiUrlError, '');
  } else {
    const urlCheck = validateEnrollmentUrl(wifiUrlInput.value, 'wifi');
    setFieldError(wifiUrlInput, wifiUrlError, urlCheck.ok ? '' : urlCheck.error);
    if (!urlCheck.ok) {
      logTo(buildLog, `ERROR: ${urlCheck.error}`);
      buildError.textContent = urlCheck.error;
      wifiUrlInput.focus();
      return;
    }
    enrollmentUrl = urlCheck.url;
  }

  const skipSetup = checkedValues('input[data-skip]');
  const restrictions = checkedValues('input[data-restriction]');

  let build;
  try {
    build = buildAllFiles({
      mode,
      enrollmentUrl,
      organizationName: orgNameInput.value,
      organizationEmail: orgEmailInput.value,
      organizationPhone: orgPhoneInput.value,
      organizationAddress: orgAddressInput.value,
      skipSetup,
      restrictions,
      tunnelUrl: mode === 'nanomdm' ? tunnelUrl : undefined,
      topic: mode === 'nanomdm' ? nanomdmInfo.topic : undefined,
      scepChallenge: mode === 'nanomdm' ? nanomdmInfo.scepChallenge : undefined,
    });
  } catch (error) {
    const message = error?.message || String(error);
    logTo(buildLog, `ERROR: ${message}`);
    buildError.textContent = message;
    return;
  }

  busy = true;
  buildBtn.disabled = true;
  buildBtn.setAttribute('aria-busy', 'true');
  try {
    let published = null;
    if (helperInfo) {
      try {
        const response = await fetch('/api/publish', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'X-FamiliOS-Client': 'dashboard' },
          body: JSON.stringify({
            cloudConfigurationPlist: build.cloudConfigurationPlist,
            enrollmentMobileconfig: build.enrollmentMobileconfig,
            restrictionsMobileconfig: build.restrictionsMobileconfig,
          }),
        });
        const result = await response.json();
        if (!response.ok || !result.ok) throw new Error(result.message || `The helper answered with status ${response.status}.`);
        published = result;
      } catch (error) {
        logTo(buildLog, `ERROR: The Mac helper did not take the files: ${error?.message || error}`);
        buildError.textContent = 'The Mac helper did not take the files.';
      }
    }

    lastBuild = build;
    showResults(build);

    logTo(buildLog, mode === 'wifi' ? 'Mode: Wi-Fi mode.' : 'Mode: NanoMDM mode.');
    logTo(buildLog, `CloudConfigurationDetails is ready. ConfigurationURL is ${build.cloudConfiguration.ConfigurationURL}.`);
    if (mode === 'nanomdm') {
      if (nanomdmInfo && nanomdmInfo.topicLocal) {
        logTo(buildLog, `The push topic is ${nanomdmInfo.topic}. This is a local placeholder topic with no Apple push. ${NO_PUSH_TOPIC_NOTE}`);
      }
      logTo(buildLog, `The NanoMDM enrollment profile is ready. The tunnel must serve it at ${build.cloudConfiguration.ConfigurationURL} and forward /scep and /mdm to this Mac.`);
      if (published) {
        logTo(buildLog, `The Mac helper has stored the files. Keep NanoMDM started (Step 3, step 1) and keep the tunnel running at ${tunnelUrl}.`);
      } else {
        logTo(buildLog, 'Note: the Mac helper is not running, so the files were not stored for the tunnel. Start the helper, select NanoMDM mode and select Build files again.');
      }
    } else if (published) {
      logTo(buildLog, `The enrollment profile is built and the Mac helper is serving it at ${published.enrollmentUrl}.`);
    } else {
      logTo(buildLog, `The enrollment profile is built. Serve the file at ${build.cloudConfiguration.ConfigurationURL} while the iPhone sets up.`);
    }
    if (restrictions.length > 0) {
      const restrictionNames = RESTRICTIONS.filter((r) => restrictions.includes(r.id)).map((r) => r.label);
      logTo(buildLog, `The restrictions profile is built with ${restrictions.length} restriction${restrictions.length === 1 ? '' : 's'}: ${restrictionNames.join('; ')}.`);
      if (published?.restrictionsUrl) logTo(buildLog, `The Mac helper is serving the restrictions profile at ${published.restrictionsUrl}.`);
    } else {
      logTo(buildLog, 'No restrictions profile was built: no restrictions are checked.');
    }
    if (skipSetup.length === 0) {
      logTo(buildLog, 'Warning: no setup panes are checked, so the iPhone will show all of them.');
    }
    for (const warning of build.warnings) logTo(buildLog, `Note: ${warning}`);
    if (mode === 'wifi' && !helperInfo) {
      logTo(buildLog, 'Note: the Mac helper is not running, so the files were not published. Start the helper and select Build files again.');
    }
    logTo(buildLog, 'RESULT: OK. The files are ready below.');
  } finally {
    busy = false;
    buildBtn.disabled = false;
    buildBtn.setAttribute('aria-busy', 'false');
  }
}

// ---------- Wi-Fi phone controls ----------

async function phoneRequest(path, body) {
  if (phoneBusy) return { ok: false, message: 'The phone request is already running.' };
  phoneBusy = true;
  updatePhoneControls();
  phoneCheckBtn.setAttribute('aria-busy', 'true');
  try {
    return await requestJson(path, body);
  } finally {
    phoneBusy = false;
    updatePhoneControls();
    phoneCheckBtn.setAttribute('aria-busy', 'false');
  }
}

async function handlePhoneCheck() {
  clearElement(phoneLog);
  logTo(phoneLog, 'Checking the phone. This can take a few seconds.');
  const result = await phoneRequest('/api/phone/status');
  if (!result.ok) {
    logTo(phoneLog, `ERROR: ${result.message}`);
    return;
  }
  const device = result.device;
  logTo(phoneLog, `Phone: ${device.name}.`);
  logTo(phoneLog, `Model: ${device.model}. iOS version: ${device.iosVersion}.`);
  logTo(phoneLog, `Connection: ${device.connection}.`);
  logTo(phoneLog, `Configuration profiles on the phone: ${device.profileCount}.`);
  logTo(phoneLog, 'RESULT: OK. The Mac helper can talk to the phone.');
}

async function handlePhoneProfiles() {
  clearElement(phoneLog);
  logTo(phoneLog, 'Reading the profile list from the phone.');
  const result = await phoneRequest('/api/phone/profiles');
  if (!result.ok) {
    logTo(phoneLog, `ERROR: ${result.message}`);
    return;
  }
  logTo(phoneLog, result.message);
  if (!result.profiles || result.profiles.length === 0) {
    logTo(phoneLog, 'No configuration profiles are on the phone.');
  } else {
    for (const profile of result.profiles) {
      logTo(phoneLog, `Profile: ${profile.displayName} (${profile.identifier}).`);
    }
  }
  logTo(phoneLog, 'RESULT: OK.');
}

async function handlePhoneInstall() {
  clearElement(phoneLog);
  if (!lastBuild || !lastBuild.restrictionsMobileconfig) {
    logTo(phoneLog, 'ERROR: There is no restrictions profile yet. Check at least one restriction and select Build files first.');
    return;
  }
  logTo(phoneLog, 'Sending the restrictions profile to the phone. The iPhone may ask you to approve it.');
  const result = await phoneRequest('/api/phone/install-restrictions', {});
  if (!result.ok) {
    logTo(phoneLog, `ERROR: ${result.message}`);
    return;
  }
  logTo(phoneLog, result.message);
  logTo(phoneLog, 'RESULT: OK. The restrictions profile was sent.');
}

// ---------- wiring ----------

function restoreFields() {
  if (settings.mode === 'nanomdm') modeNanoMdm.checked = true;
  else modeWifi.checked = true;
  orgNameInput.value = settings.organizationName;
  orgEmailInput.value = settings.organizationEmail;
  orgPhoneInput.value = settings.organizationPhone;
  orgAddressInput.value = settings.organizationAddress;
  wifiUrlInput.value = settings.wifiEnrollmentUrl;
  nanomdmTunnelInput.value = settings.nanomdmTunnelUrl;
}

function persistFields() {
  if (isRemote) return;
  settings.organizationName = orgNameInput.value;
  settings.organizationEmail = orgEmailInput.value;
  settings.organizationPhone = orgPhoneInput.value;
  settings.organizationAddress = orgAddressInput.value;
  settings.wifiEnrollmentUrl = wifiUrlInput.value;
  settings.nanomdmTunnelUrl = nanomdmTunnelInput.value;
  settings.skipSetup = checkedValues('input[data-skip]');
  settings.restrictions = checkedValues('input[data-restriction]');
  saveSettings();
}

function attachEvents() {
  for (const radio of [modeWifi, modeNanoMdm]) {
    radio.addEventListener('change', () => {
      applyMode();
      if (getMode() === 'wifi' && helperInfo && !wifiUrlInput.value.trim()) wifiUrlInput.value = helperInfo.enrollmentUrl;
      if (getMode() === 'nanomdm') refreshNanoMdmStatus();
    });
  }

  for (const input of [orgNameInput, orgEmailInput, orgPhoneInput, orgAddressInput, wifiUrlInput, nanomdmTunnelInput]) {
    input.addEventListener('input', () => {
      persistFields();
      if (input === orgNameInput || input === orgEmailInput) {
        const errEl = input === orgNameInput ? orgNameError : orgEmailError;
        if (errEl.textContent) {
          const check = validateOrganization({ organizationName: orgNameInput.value, organizationEmail: orgEmailInput.value });
          setFieldError(input, errEl, check.errors[input === orgNameInput ? 'organizationName' : 'organizationEmail'] || '');
        }
      }
      if (input === wifiUrlInput) {
        if (wifiUrlError.textContent) {
          const check = validateEnrollmentUrl(input.value, 'wifi');
          setFieldError(input, wifiUrlError, check.ok ? '' : check.error);
        }
      }
      if (input === nanomdmTunnelInput && nanomdmTunnelError.textContent) {
        const check = validateTunnelUrl(input.value);
        setFieldError(input, nanomdmTunnelError, check.ok ? '' : check.error);
      }
    });
    input.addEventListener('blur', () => {
      if (input === orgNameInput) {
        const check = validateOrganization({ organizationName: orgNameInput.value, organizationEmail: orgEmailInput.value });
        setFieldError(orgNameInput, orgNameError, check.errors.organizationName || '');
      } else if (input === orgEmailInput) {
        const check = validateOrganization({ organizationName: orgNameInput.value, organizationEmail: orgEmailInput.value });
        setFieldError(orgEmailInput, orgEmailError, check.errors.organizationEmail || '');
      } else if (input === wifiUrlInput) {
        if (input.value.trim() === '') return;
        const check = validateEnrollmentUrl(input.value, 'wifi');
        setFieldError(input, wifiUrlError, check.ok ? '' : check.error);
      } else if (input === nanomdmTunnelInput) {
        if (input.value.trim() === '') return;
        const check = validateTunnelUrl(input.value);
        setFieldError(input, nanomdmTunnelError, check.ok ? '' : check.error);
      }
    });
  }

  nanomdmPushCertFile.addEventListener('change', async () => {
    const file = nanomdmPushCertFile.files && nanomdmPushCertFile.files[0];
    pushCertFileText = '';
    if (file) {
      try {
        pushCertFileText = await file.text();
        nanomdmPushStatus.textContent = `Push certificate file chosen: ${file.name}.`;
      } catch {
        nanomdmPushStatus.textContent = 'ERROR: Could not read the push certificate file. Type its path instead.';
      }
    }
  });
  nanomdmPushKeyFile.addEventListener('change', async () => {
    const file = nanomdmPushKeyFile.files && nanomdmPushKeyFile.files[0];
    pushKeyFileText = '';
    if (file) {
      try {
        pushKeyFileText = await file.text();
        nanomdmPushStatus.textContent = `Private key file chosen: ${file.name}.`;
      } catch {
        nanomdmPushStatus.textContent = 'ERROR: Could not read the private key file. Type its path instead.';
      }
    }
  });

  skipFields.addEventListener('change', persistFields);
  restrictFields.addEventListener('change', persistFields);

  skipAllBtn.addEventListener('click', () => {
    for (const box of skipFields.querySelectorAll('input[type="checkbox"]')) box.checked = true;
    persistFields();
    skipAllBtn.focus();
  });
  skipNoneBtn.addEventListener('click', () => {
    for (const box of skipFields.querySelectorAll('input[type="checkbox"]')) box.checked = false;
    persistFields();
    skipNoneBtn.focus();
  });

  nanomdmInstallBtn.addEventListener('click', handleNanoMdmInstall);
  nanomdmStartBtn.addEventListener('click', handleNanoMdmStart);
  nanomdmStopBtn.addEventListener('click', handleNanoMdmStop);
  nanomdmMakeCsrBtn.addEventListener('click', handleMakeCsr);
  nanomdmUploadPushBtn.addEventListener('click', handleUploadPush);
  nanomdmSaveTunnelBtn.addEventListener('click', handleSaveTunnel);
  nanomdmCheckTunnelBtn.addEventListener('click', handleSaveTunnel);
  nanomdmRefreshBtn.addEventListener('click', async () => {
    logTo(nanomdmLog, 'Refreshing the NanoMDM status and the phone list.');
    await refreshNanoMdmStatus();
    logTo(nanomdmLog, 'RESULT: OK. The phone list is up to date.');
  });
  nanomdmSuperviseBtn.addEventListener('click', () => handleSupervise(false));
  nanomdmSuperviseOnlyBtn.addEventListener('click', () => handleSupervise(true));

  remoteRefreshBtn.addEventListener('click', handleRemoteRefresh);
  remoteSignOutBtn.addEventListener('click', handleSignOut);

  pinSaveBtn.addEventListener('click', handlePinSave);
  pinRemoveBtn.addEventListener('click', handlePinRemove);
  for (const input of [pinCurrent, pinNew, pinConfirm]) {
    input.addEventListener('keydown', (event) => {
      if (event.key === 'Enter') {
        event.preventDefault();
        handlePinSave();
      }
    });
  }

  buildBtn.addEventListener('click', handleBuild);
  phoneCheckBtn.addEventListener('click', handlePhoneCheck);
  phoneProfilesBtn.addEventListener('click', handlePhoneProfiles);
  phoneInstallBtn.addEventListener('click', handlePhoneInstall);

  // Keep the enrolled phone list and NanoMDM state current while the page is open.
  setInterval(() => {
    if (nanomdmBusy || busy || document.visibilityState !== 'visible') return;
    if (!isRemote && getMode() !== 'nanomdm') return;
    const list = deviceTargets().list;
    if (list.contains(document.activeElement)) return;
    refreshNanoMdmStatus();
  }, 5000);
}

async function init() {
  restoreFields();
  buildSkipList();
  buildRestrictionList();
  attachEvents();

  let session = null;
  try {
    const response = await fetch('/api/session', { cache: 'no-store' });
    if (response.ok) session = await response.json();
  } catch {
    session = null;
  }
  isRemote = Boolean(session && session.ok === true && session.remote === true);

  applyMode();
  if (isRemote) {
    await refreshNanoMdmStatus();
  } else {
    await refreshPinStatus();
    await loadHelperInfo();
  }
}

init();
