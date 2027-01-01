# FamiliOS

FamiliOS is a free, VoiceOver-accessible dashboard for parental controls on
Andrew's own iPhone. It runs on the Mac with one short command and opens in
Safari or Chrome at `http://localhost:8787`.

It has two modes:

- **Wi-Fi mode**: the Mac helper serves the enrollment profile on the local
  Wi-Fi network and answers the MDM check-in with an empty plist. It needs no
  Apple Developer account, no push certificate and no sign-up.
- **NanoMDM mode**: the Mac helper installs and runs
  [NanoMDM](https://github.com/micromdm/nanomdm) (free and open source) and
  MicroMDM's SCEP server on this Mac. The FamiliOS page is the dashboard that
  manages the iPhone through NanoMDM. It needs a free https tunnel. An Apple
  push certificate is optional: without one the phone still enrolls and
  checks in with NanoMDM by itself every few hours, and instant push is off.
  There is no third-party MDM service and no account with anyone.

The same dashboard can also be opened from your manager phone (or any other
phone or computer) through a second free https tunnel pointed at port 8787.
Anything that does not come from the Mac itself must enter a PIN first. The
Mac stays the server: **the Mac must stay on and online**, and the managed
iPhone only needs internet.

It builds two kinds of files:

- **`CloudConfigurationDetails.plist`** for the supervised iPhone. In
  NanoMDM mode the page's one USB supervision step uses the current file
  from Step 6 for the partial backup restore, then sets it on the phone
  with `SetCloudConfiguration`. No separate supervisor tool is needed; the
  supervisor code is part of FamiliOS in `supv/`.
- **`.mobileconfig` profiles**: an enrollment profile (Wi-Fi mode or NanoMDM
  mode) and a restrictions profile (both modes).

It is free. It has no accounts of its own. It never asks for an Apple ID
password, never stores secrets from Apple, and never erases the phone. Your
typing is saved in this browser only.

## Get it on your Mac

First install the free tunnel tools you need. Homebrew is free (<https://brew.sh>).

```bash
brew install cloudflared
```

If you pick Tailscale for the https tunnel, also run:

```bash
brew install tailscale
```

Then download FamiliOS from GitHub and start it:

```bash
git clone https://github.com/s727276/familios.git
```

```bash
cd familios
```

```bash
python3 server.py
```

Open `http://localhost:8787` on the Mac. `git` comes with the macOS Command
Line Tools (run `xcode-select --install` if Terminal asks for it). No npm or
pip packages are needed. The repository is public:
<https://github.com/s727276/familios>.

## Start it on the Mac

You need `python3` (it comes with the macOS Command Line Tools; check with
`python3 --version`). No npm packages, no pip packages, no paid services.

Run one command at a time in Terminal:

```bash
cd familios
```

```bash
python3 server.py
```

The helper prints:

```text
FamiliOS helper is running.
  On this Mac, open:   http://localhost:8787
  On the iPhone:       http://192.168.x.x:8787/enroll/enrollment.mobileconfig  (Wi-Fi mode enrollment URL)
  NanoMDM mode:       tunnel target http://127.0.0.1:19100 (NanoMDM is started for you if installed)
  Remote dashboard:   point a second free https tunnel at http://127.0.0.1:8787, set a PIN in Settings on the Mac
                      and open the tunnel address on your other phone. The Mac must stay on and online.
  Press Control-C to stop.
```

It also opens `http://localhost:8787` in your default browser. If the browser
does not open, type that address in Safari or Chrome yourself.

- macOS may ask "Do you want the application python3 to accept incoming
  network connections?". Choose **Allow** so the iPhone can reach the helper
  in Wi-Fi mode.
- To stop the helper, press **Control-C** in Terminal. NanoMDM and the SCEP
  server stop with it.
- Optional flags: `python3 server.py --port 9000`, `--no-open`, `--data-dir PATH`.
- If port 8787 is busy, the helper says so. Try `python3 server.py --port 8788`.
  The NanoMDM tunnel target stays on port 19100.

## The page, step by step

All controls are plain text with real labels. The tab order follows the steps.
Status messages are live regions, so VoiceOver reads each new line.

1. **Choose a mode.** Two radio buttons:
   - **Wi-Fi mode**: the iPhone and the Mac must be on the same Wi-Fi
     network. The Mac helper serves the enrollment profile on your network.
     No Apple Developer account, no push certificate, no sign-up.
   - **NanoMDM mode**: your own NanoMDM server runs on this Mac through the
     helper. The iPhone enrolls once with an https tunnel address, then shows
     up in the phone list on this page. You need a free https tunnel. An Apple
     push certificate is optional: without one the phone still enrolls and
     checks in every few hours, and instant push is off.
2. **Organization details.** Name (required, default `Andrew's iPhone`),
   email, phone and address (optional). They go into
   CloudConfigurationDetails.
3. **Enrollment setup.**
   - In Wi-Fi mode the helper fills in
     `http://<Mac Wi-Fi address>:8787/enroll/enrollment.mobileconfig`.
   - In NanoMDM mode this section has steps 1 to 3: run NanoMDM, make the
     Apple push certificate (optional), and save the https tunnel address (see
     **NanoMDM mode** below).
4. **Setup panes to skip.** 30 checkboxes with plain labels and one-line
   hints. All are checked to start. Use **Check all setup panes** and
   **Uncheck all setup panes** for quick changes.
5. **Basic restrictions.** 9 checkboxes. Unchecked to start: no restrictions
   profile is built when nothing is checked.
6. **Build files.** Checks the form, builds the files and shows three download
   links plus a "Show the text of the files" preview. In Wi-Fi mode the helper
   also starts serving the files and prints the URLs in the status log. In
   NanoMDM mode the helper stores the files, and the tunnel serves the
   enrollment profile at ConfigurationURL.
7. **Connect the iPhone.**
   - In Wi-Fi mode: **Phone controls over Wi-Fi** (see below).
   - In NanoMDM mode: steps 4 and 5: supervise the iPhone by USB once, then
     manage it from the enrolled phone list (see **NanoMDM mode** below).

VoiceOver notes: each checkbox is followed by its hint text, linked with
`aria-describedby`. Errors are in `role="alert"` regions. The build status,
NanoMDM status and phone status are `role="log"` regions. The Build files
button is checked before any work: a missing organization name, a malformed
email, a bad URL or a missing tunnel gives one error line and moves focus to
the field to fix.

## Wi-Fi mode

What the helper does on the Mac:

- Serves the dashboard at `http://localhost:8787`.
- Serves the built files on the local network:
  - `/enroll/enrollment.mobileconfig`
  - `/enroll/restrictions.mobileconfig`
- Answers the MDM check-in and command poll that the enrollment profile
  points to (`/mdm/checkin`, `/mdm/server`) with an empty plist. Each
  request is printed in the Terminal, for example
  `[FamiliOS] Phone check-in: Authenticate (phone 00008110...) (check-in)`.
- Keeps the published files in `familios/data/` so a restart can serve them
  again.
- Offers the **Phone controls over Wi-Fi** section (see below).

How to use it with the iPhone:

1. Turn off Find My on the iPhone and make a full backup, as you already do.
2. Choose **Wi-Fi mode**, fill in the organization details, pick the panes to
   skip and any restrictions, then select **Build files**.
3. Select **Build files**. The `CloudConfigurationDetails.plist` holds the
   helper's LAN URL as `ConfigurationURL`.
4. Run the partial restore with that file and the supervisor code in
   `familios/supv/`. In NanoMDM mode the Step 7 **Supervise iPhone by USB**
   button does the whole restore and supervision in one USB step. The iPhone
   shows "Restore Completed", then "this iPhone is owned by <org>", then it
   downloads the enrollment profile from the Mac helper. Keep the helper
   running until setup finishes.
5. Install the restrictions profile with **Install restrictions profile** in
   the phone controls, or open `familios-restrictions.mobileconfig` on the
   iPhone.

**Wi-Fi mode limits (read this).** The enrollment URL and the MDM `ServerURL`
and `CheckInURL` in the enrollment profile use plain `http://` on your local
network, as requested for this mode. Apple's documentation says the MDM
payload URLs must be `https://` and that the enrollment profile is expected
to come over a trusted connection. So the iPhone may refuse to download the
profile or may refuse the MDM payload. The enrollment profile contains a
made-up push topic (`com.apple.mgmt.External.<random GUID>`) because Wi-Fi
mode has no APNs certificate, and the helper has no push channel: it can only
answer check-ins and polls when the phone contacts it. If the iPhone rejects
Wi-Fi mode, use **NanoMDM mode**, which has a real https tunnel. A push
certificate is optional in NanoMDM mode (see Step 2).

## NanoMDM mode

NanoMDM mode keeps everything on this Mac. The Mac helper does the setup and
runs three local services behind one small proxy:

- NanoMDM (`nanomdm`, v0.9.0 from micromdm/nanomdm releases) on a local port
  (`127.0.0.1` only).
- MicroMDM's SCEP server (`scepserver`, v2.3.0 from micromdm/scep releases)
  on a local port, with its own certificate authority in
  `familios/data/nanomdm/scep-depot/`. It gives each iPhone its enrollment
  certificate.
- A small proxy on `http://127.0.0.1:19100` that serves the enrollment and
  restrictions profiles and forwards `/scep` to the SCEP server and `/mdm` to
  NanoMDM. The NanoMDM control API (`/v1/...`) stays on 127.0.0.1 and is
  **never** forwarded through the proxy or the tunnel.

### Step 1. Run NanoMDM on this Mac

- Select **Install NanoMDM programs**. The helper downloads the official
  release zips for macOS (Apple silicon or Intel) from GitHub into
  `familios/data/nanomdm/bin/`. If you already have the program files, open
  "Use program files you downloaded yourself" and type their paths.
- Select **Start NanoMDM**. The helper:
  - makes the SCEP CA once with `scepserver ca -init`,
  - starts `scepserver -depot <depot> -port <local> -challenge <random>
    -allowrenew 0`,
  - starts `nanomdm -ca <depot>/ca.pem -api <random key> -listen
    127.0.0.1:<local> -storage filekv -storage-dsn <dir> -webhook-url
    http://127.0.0.1:<helper port>/nanomdm/webhook`,
  - starts the local proxy on `127.0.0.1:19100`.

The helper generates a random NanoMDM API key and SCEP challenge once and
keeps them in `familios/data/nanomdm/state.json`. **Stop NanoMDM** stops all
three services. If NanoMDM is installed when you start the helper, the helper
starts it for you.

### Step 2. Make the Apple push certificate (optional)

**You can skip this step.** NanoMDM works with no Apple push certificate.
Apple now gives a push certificate only to approved MDM vendors, so a push
certificate may not be possible for you.

When NanoMDM starts without a push certificate, the helper makes a local
placeholder push topic of the form
`com.apple.mgmt.External.<random UUID>` and saves it in
`familios/data/nanomdm/state.json`. The state marks it as
`"topicLocal": true` with `"topicLabel": "local topic with no Apple push"`.
The helper uses that topic for the MDM payload `Topic`, the enrollment
profile and the phone list (the phone reports the topic on every check-in,
and NanoMDM builds its enrollment IDs from it). The page labels it as a
local placeholder topic with no Apple push.

With no push certificate:

- The phone still enrolls in NanoMDM and checks in with NanoMDM by itself
every few hours. It runs waiting commands and profiles at that check-in.
- **Instant push is off.** The page does not send a command to the phone
right away. Actions that need instant push, such as locking the phone in
seconds, do not work.
- Commands and profiles stay queued in NanoMDM until the next check-in. The
page says they will arrive at the next check-in instead of failing.

The rest of this step is only for a real push certificate. If you give
NanoMDM a real certificate later, it replaces the local placeholder topic
exactly as before:

1. Select **Make a new key and certificate request (CSR)**. The helper uses
   `openssl` to make:
   - `familios/data/nanomdm/push/push.key` (private key, mode 600),
   - `familios/data/nanomdm/push/push.csr` (certificate request).
   You can also make a CSR and key yourself with `openssl` or MicroMDM's
   mdmcert tools (`mdmutil`, `mdmctl`). For example:
   `openssl req -out push.csr -newkey rsa:2048 -keyout push.key -nodes -subj "/CN=FamiliOS MDM Push Certificate"`.
2. Open <https://identity.apple.com/pushcert/> in your browser and sign in
   with a free Apple ID. No paid Apple Developer account is needed. Choose
   **Create a Certificate**, accept the terms, upload the CSR, then download
   the certificate file (`.pem` or `.cer`).
3. Give the certificate and the private key to NanoMDM on the page. Pick the
   files or type their paths on this Mac. The helper sends the certificate
   and the (unencrypted) key to NanoMDM at `PUT /v1/pushcert` and shows the
   **push topic** (for example
   `com.apple.mgmt.External.e3b8ceac-1f18-2c8e-8a63-dd17d99435d9`). The topic
   goes into the enrollment profile when you build the files.

NanoMDM keeps the push certificate in its own `filekv` storage. FamiliOS does
not store your Apple ID, password or any Apple certificate in the browser.
When a real certificate is accepted, the helper sets `"topicLocal": false`,
replaces the placeholder topic with the real one and turns instant push on.
Renew the push certificate once a year with the **Renew** button at the same
Apple portal (renew, do not create a new one, so the topic stays the same).

### Step 3. Give this Mac a real https address (tunnel)

iOS only trusts https for the enrollment profile, so the iPhone cannot use a
plain local network address. Use one free tunnel that forwards to the
helper's local tunnel port `http://127.0.0.1:19100`:

- **Cloudflare Tunnel, no account:** install `cloudflared`, then run
  `cloudflared tunnel --url http://127.0.0.1:19100`. It prints an address like
  `https://random-name.trycloudflare.com`. Keep it running. This address can
  change each time you start it.
- **Tailscale HTTPS:** install Tailscale and sign in, turn on HTTPS in the
  Tailscale admin console, then run
  `tailscale serve --bg http://127.0.0.1:19100` for your own devices, or
  `tailscale funnel --bg http://127.0.0.1:19100` for the internet. The
  address looks like `https://your-mac.tailnet-name.ts.net`.

Type the tunnel address in **Tunnel address (https)** and select **Save
tunnel address**. The helper checks it by calling
`https://<tunnel>/scep?operation=GetCACert` through the tunnel. If the check
fails the address is still saved and the page says why (usually the tunnel
program is not running, or it points at another port).

What the tunnel can reach:

| Path | Goes to |
| --- | --- |
| `/enroll/enrollment.mobileconfig` | the enrollment profile built on this page |
| `/enroll/restrictions.mobileconfig` | the restrictions profile built on this page |
| `/scep` | the local SCEP server (for the iPhone's enrollment certificate) |
| `/mdm` | the local NanoMDM MDM endpoint |
| anything else (including `/v1/...`) | 404 |

### Step 4. Build the files, then supervise the iPhone by USB once

Select **Build files** in Step 6. In NanoMDM mode FamiliOS builds:

- `CloudConfigurationDetails.plist`, with
  `ConfigurationURL = https://<tunnel>/enroll/enrollment.mobileconfig`,
- `familios-enrollment.mobileconfig`, with a SCEP payload (URL
  `https://<tunnel>/scep`, the helper's challenge) and an MDM payload
  (`ServerURL = https://<tunnel>/mdm`, the push topic from Step 2 or the
  local placeholder topic when there is no push certificate,
  `SignMessage = true`, `IdentityCertificateUUID` pointing at the SCEP
  payload),
- `familios-restrictions.mobileconfig` when at least one restriction is
  checked.

The Mac helper stores all three files, and the tunnel serves the enrollment
profile at the ConfigurationURL.

Then connect the iPhone to the Mac with a USB cable and unlock it. In Step 7,
first turn off Find My on the iPhone and make a full backup with Finder or
iCloud. Check the box **I turned off Find My and made a full backup**, then
select **Supervise iPhone by USB**. This is one USB step; no separate tool is
needed. The Mac helper runs the supervisor code from `familios/supv/` and
does the whole job:

1. Checks that the iPhone is connected, unlocked and on iOS 27. It refuses a
   locked, untrusted or wrong-iOS iPhone, and it asks you to turn off Find My
   and make a backup first.
2. Pairs this Mac with the iPhone if needed. Tap Trust and type your passcode
   on the iPhone only. The helper never asks for your Apple ID password or
   your passcode on the Mac.
3. Makes the small backup with the `CloudConfigurationDetails.plist` from
   the current Step 6 build. It reads the current file for every run, so a
   changed tunnel address is never stale. Then it restores that backup
   without system files: `idevicebackup2 -u <UDID> restore --skip-apps
   --remove --reboot <backup folder>`. It never uses `--system` and never
   erases the iPhone.
4. Tells you what to do on the iPhone screen, one step at a time: wait for the
   restart, type your passcode on the iPhone, tap Trust if asked, stop on the
   "Restore Completed" screen and do not tap Continue yet.
   `idevicebackup2` often prints a restore error at the end because the iPhone
   restarts and disconnects during the reboot. When that happens, the helper
   reads the iPhone state over USB. If the iPhone is in the setup screens, the
   helper continues to `SetCloudConfiguration`. If the iPhone is still in
   normal mode, the helper stops and sends nothing.
5. Pairs again if needed, sends the existing `SetCloudConfiguration` with
   `IsSupervised = true` and the current `ConfigurationURL`, and reads
   `GetCloudConfiguration` back. It retries while the iPhone finishes
   restarting.
6. If the iPhone is already on the setup screen (for example after a restore
   error, or while you fix something), check the same confirm box and select
   **Send supervision setting only (phone is in setup)** next to **Supervise
   iPhone by USB**. This button skips the backup and the restore and goes
   straight to pairing if needed, `SetCloudConfiguration`, and the
   `GetCloudConfiguration` read-back. It uses the same safety checks and
   refusals: iOS 27 only, unlocked and trusted. It writes the same plain lines
   and log file.
7. Writes plain lines that start with `OK:`, `ERROR:`, `STEP`, `NEXT:` or
   `RESULT:` to the page log and to the plain text log file
   `~/Downloads/supervisor/supervisor-<date>-<time>.log`. The small backup is
   saved in `~/Downloads/supervisor/backup-<date>-<time>/`.

The USB step needs `idevicebackup2` on the Mac:

```bash
brew install libimobiledevice
```

It also makes a private Python environment at `~/Library/Application
Support/iPhoneSupervisor/.venv` with `pymobiledevice3==11.85.0` on the first
run. That needs internet once and can take 1 to 2 minutes.

After that, the iPhone downloads the enrollment profile from the tunnel,
enrolls in NanoMDM (SCEP certificate, then `Authenticate` and `TokenUpdate`),
and shows up in the phone list. Keep NanoMDM and the tunnel running.

### Step 5. Manage the enrolled iPhone

NanoMDM sends events to the helper at `POST /nanomdm/webhook`. The helper uses
them to list the enrolled iPhone (UDID, name once known, last contact, last
command result, profile count) in the phone list.

For each phone in the list:

| Button | What happens |
| --- | --- |
| Refresh phone info | Queues a `DeviceInformation` command (`DeviceName`, `ModelName`, `ProductName`, `OSVersion`, `SerialNumber`) |
| List profiles on iPhone | Queues a `ProfileList` command; the count appears in the phone list |
| Install restrictions profile | Queues an `InstallProfile` command with the restrictions profile from Step 6; the iPhone may ask you to tap Install |

Commands are sent to NanoMDM at `PUT /v1/enqueue/<enrollment ID>`; NanoMDM
queues the command and sends an APNs push when a real push certificate is
loaded. **The Mac must be on and online.** NanoMDM runs on this Mac, and the
iPhone must reach the tunnel address to receive commands and profiles. If the
Mac is off, NanoMDM is stopped, or the tunnel is down, the command waits in
NanoMDM and the iPhone receives nothing until it can connect again.

With no Apple push certificate (local placeholder topic), NanoMDM starts and
answers CheckIn (`Authenticate`, `TokenUpdate`, `Tick`) with no push
certificate loaded. Enqueue still stores the command; NanoMDM then reports a
push error because there is no APNs data. The helper treats that answer as
queued (not as a failure) and the page says the command waits for the next
check-in. The phone list refreshes every 5 seconds while
the page is open in NanoMDM mode, and when you select **Refresh phone list**.

## Remote dashboard from your other phone (PIN)

You can manage the enrolled iPhone from a second, unmanaged phone such as
your daily iPhone. The Mac is still the server. **The Mac must stay on and
online.** The managed iPhone only needs internet for commands and profiles.

1. On the Mac, open `http://localhost:8787` and go to **Settings on the Mac**.
2. Type a PIN (6 to 12 digits, numbers only) twice and select **Save PIN**.
   Only a hash is stored, in `familios/data/auth.json` (PBKDF2-HMAC-SHA256,
   random salt, file mode 600). The PIN is never saved for you and never sent
   back by the helper.
3. Start a **second free tunnel** on the Mac that points to the dashboard port
   `http://127.0.0.1:8787` (not the NanoMDM tunnel on port 19100):
   - Cloudflare Tunnel, no account:
     `cloudflared tunnel --url http://127.0.0.1:8787`
   - Tailscale HTTPS: `tailscale serve --bg http://127.0.0.1:8787` for your own
     devices, or `tailscale funnel --bg http://127.0.0.1:8787` for the internet.
4. Open the https address printed by that tunnel in Safari on your manager
   phone and enter the PIN.

What the remote page shows (and what it refuses):

| From another phone (after the PIN) | Works only on the Mac |
| --- | --- |
| Phone list, Refresh phone info, List profiles on iPhone, Install restrictions profile | Install/start/stop NanoMDM, push certificate upload, CSR download, tunnel address, Build files, Settings and PIN |
| NanoMDM status and enrolled phone list (stripped view: no SCEP challenge, no file paths, no logs, no events, no API key, no `state.json`) | Phone controls over USB, `/enroll/*`, `/mdm/*`, `/nanomdm/webhook` |
| Read-only enroll steps and the statement that the Mac must stay on and online | `GET /api/auth`, `POST /api/auth/pin`, `POST /api/auth/remove` |

How the PIN gate works:

- Local requests from the Mac (`Host` is `localhost`, `127.0.0.1` or `[::1]`,
  no tunnel headers, peer is loopback) need no PIN. Anything else — another
  device on the network, or a tunnel request (the tunnel program connects
  from 127.0.0.1, so its forwarding headers and `Host` name are checked) — is
  asked for the PIN before it gets any page, script or data.
- Without a valid session, `GET /` and `/login` show a small PIN page, and
  `/api/*` and `/js/app.js` answer 401. Only the login page and its stylesheet
  are served.
- A correct PIN gives a random session cookie (`familios_session`, HttpOnly,
  SameSite=Lax, Secure when the request came over https). Sessions last 30
  minutes without use and 12 hours at most. Changing or removing the PIN
  signs out every remote session.
- Wrong PINs are rate limited per client: 5 wrong PINs in 10 minutes lock the
  client out for 5 minutes, then 10, then 15 minutes at most. The answer is
  HTTP 429 with the wait in seconds and a plain message.
- Remote actions that change the iPhone need the `X-FamiliOS-Client: dashboard`
  header, so a plain link or form on another site cannot trigger them.
- The NanoMDM control API and `state.json` stay on `127.0.0.1` exactly as
  before and are never exposed by the dashboard tunnel. The existing MDM
  tunnel to port 19100 is unchanged; the dashboard tunnel goes to port 8787.

Limits to know about:

- Free quick tunnels (Cloudflare `trycloudflare.com`) get a new random address
  each time you start them, and anyone who knows the address can open the PIN
  page. Your PIN and the rate limit protect the dashboard; do not share the
  address. Tailscale is tied to your own tailnet login and is the stronger
  choice when you can use it.
- Anything that can be done without a PIN from the Mac itself (Build files,
  tunnel settings, push certificate) cannot be done from the phone, on
  purpose.
- The phone page is only as available as the Mac: if the Mac sleeps or goes
  offline, the phone shows "The Mac helper could not be reached".

## What goes into CloudConfigurationDetails.plist

| Key | Value |
| --- | --- |
| `IsSupervised` | `true` |
| `AllowPairing` | `true` |
| `ConfigurationSource` | `2` |
| `IsMandatory` | `true` |
| `IsMultiUser` | `false` |
| `IsMDMUnremovable` | `true` |
| `OrganizationName` | your text (default `Andrew's iPhone`) |
| `OrganizationEmail` | your text (may be empty) |
| `OrganizationPhone` | your text (may be empty) |
| `OrganizationAddress` | your text (may be empty) |
| `OrganizationMagic` | a random GUID (new on each build) |
| `ConfigurationURL` | the enrollment URL (the helper's LAN URL in Wi-Fi mode, `https://<tunnel>/enroll/enrollment.mobileconfig` in NanoMDM mode) |
| `SkipSetup` | the checked setup pane keys, in the standard order |

No other keys are added (none of the iOS 26-and-older keys).

### SkipSetup keys (30, checked by default)

`Android`, `Appearance`, `AppleID`, `AppStore`, `Biometric`, `Diagnostics`,
`DisplayTone`, `FileVault`, `HomeButtonSensitivity`, `iCloudDiagnostics`,
`CloudStorage`, `iMessageAndFaceTime`, `Location`, `OnBoarding`, `Passcode`,
`Payment`, `Privacy`, `Registration`, `Restore`, `RestoreCompleted`,
`UpdateCompleted`, `ScreenTime`, `ScreenSaver`, `SIMSetup`, `SoftwareUpdate`,
`TapToSetup`, `TOS`, `WatchMigration`, `Zoom`, `Welcome`.

## What goes into the restrictions profile

The profile is a standard `Configuration` profile with
`PayloadRemovalDisallowed` set to true. Each checked restriction adds one
payload key:

| Checkbox | Payload | Key set to `false` |
| --- | --- | --- |
| Block Safari | `com.apple.applicationaccess` | `allowSafari` |
| Block the camera | `com.apple.applicationaccess` | `allowCamera` |
| Block FaceTime | `com.apple.applicationaccess` | `allowVideoConferencing` |
| Block installing and updating apps | `com.apple.applicationaccess` | `allowAppInstallation` |
| Block deleting apps | `com.apple.applicationaccess` | `allowAppRemoval` |
| Block in-app purchases | `com.apple.applicationaccess` | `allowInAppPurchases` |
| Block Siri | `com.apple.applicationaccess` | `allowAssistant` |
| Block Erase All Content and Settings | `com.apple.applicationaccess` | `allowEraseContentAndSettings` |
| Limit adult websites | `com.apple.webcontent-filter` | `FilterType` = `BuiltIn`, `AutoFilterEnabled` = `true`, `FilterBrowsers` = `true`, `FilterSockets` = `true` |

Some keys need a supervised iPhone (for example `allowAppRemoval`,
`allowAppInstallation`, `allowVideoConferencing`, `allowEraseContentAndSettings`).
`allowInAppPurchases` is an older key; newer iOS versions may ignore it.

## Enrollment profiles

**Wi-Fi mode**: a `Configuration` profile containing one `com.apple.mdm`
payload:

- `ServerURL`: `http://<Mac Wi-Fi address>:8787/mdm/server`
- `CheckInURL`: `http://<Mac Wi-Fi address>:8787/mdm/checkin`
- `Topic`: `com.apple.mgmt.External.<random GUID>` (no APNs certificate in
  this mode)
- `ServerCapabilities`: `["com.apple.mdm.per-user-connections"]`
- `SignMessage`: `false`, `CheckOutWhenRemoved`: `true`

**NanoMDM mode**: a `Configuration` profile with two payloads:

- `com.apple.security.scep`:
  - `PayloadContent.URL`: `https://<tunnel>/scep`
  - `PayloadContent.Challenge`: the helper's SCEP challenge
  - `PayloadContent.Key Type` `RSA`, `Key Usage` `5`, `Keysize` `2048`
- `com.apple.mdm`:
  - `ServerURL`: `https://<tunnel>/mdm` (NanoMDM uses `/mdm` for both
    check-ins and commands; there is no separate `CheckInURL`)
  - `Topic`: the push topic from the Apple push certificate, or the local
    placeholder `com.apple.mgmt.External.<random UUID>` when there is no
    push certificate
  - `IdentityCertificateUUID`: the SCEP payload's `PayloadUUID`
  - `SignMessage`: `true` (NanoMDM reads the device certificate from the
    `Mdm-Signature` header)
  - `CheckOutWhenRemoved`: `true`, `AccessRights`: `8191`
  - `ServerCapabilities`: `["com.apple.mdm.per-user-connections"]`

Every payload gets a UUID and a `PayloadIdentifier` under the profile's
identifier. The top level has `PayloadRemovalDisallowed` set to true.

## Phone controls over Wi-Fi (Wi-Fi mode only)

When the Mac helper is running, the page shows **Phone controls over Wi-Fi**.
The helper talks to the iPhone through `usbmuxd` using this Mac's pairing
record. No push certificate is needed.

Prerequisite: connect the iPhone to the Mac by USB once, select the iPhone in
Finder, and turn on **Sync with this iPhone over Wi-Fi** on the General tab.
Or simply keep the iPhone connected by USB. Keep the iPhone unlocked.

| Button | What the helper does | Without push? |
| --- | --- | --- |
| Check phone status | Lists devices in usbmuxd, starts a lockdown session with TLS, reads name, model, iOS version, and lists profiles through `com.apple.mobile.MCInstall` | Yes |
| List profiles on phone | `GetProfileList` through MCInstall | Yes |
| Install restrictions profile | `InstallProfile` with the last built restrictions profile | Yes (the iPhone may ask you to tap Install) |

The Step 7 **Supervise iPhone by USB** button in NanoMDM mode uses the
supervisor code in `familios/supv/` for the whole USB step: pairing, the small
backup with the current `CloudConfigurationDetails.plist`, the partial
restore with `idevicebackup2` (`--skip-apps --remove --reboot`, never
`--system`), then `SetCloudConfiguration` with `IsSupervised = true` and the
current `ConfigurationURL`, and the `GetCloudConfiguration` read-back. If
`idevicebackup2` reports a restore error but the iPhone is now in the setup
screens, the helper reads the iPhone state over USB and continues to
`SetCloudConfiguration` instead of stopping. If the iPhone is still in normal
mode, it stops and sends nothing. The second button, **Send supervision
setting only (phone is in setup)**, skips the backup and the restore for an
iPhone that is already on the setup screen: it pairs if needed, sends
`SetCloudConfiguration`, and reads `GetCloudConfiguration` back with the
same checks and log. Neither button erases the phone, and neither asks for
an Apple ID password or a passcode on the Mac.

The helper uses only Python's standard library: `usbmuxd` plist messages over
`/var/run/usbmuxd`, lockdown framing (4-byte big-endian length + XML plist),
TLS with the pairing record's host certificate and key, and MCInstall
requests. The pairing record comes from usbmuxd's `ReadPairRecord` for the
phone's UDID. The helper never erases the phone, never runs `EraseDevice`,
and never asks for an Apple ID.

If there is no phone or no pairing record, the phone log says so in one
plain line (for example `ERROR: usbmuxd is not running...`).

## Run the tests

From the `familios` folder (no packages to install):

```bash
node --test test/*.test.mjs
```

```bash
python3 -m unittest discover -s test -p 'test_*.py'
```

Or both with `npm test` if npm is installed.

### Tested (all pass in this workspace)

**JS: 40 tests**

- `test/skipsetup.test.mjs`: the 30 `SkipSetup` keys in the same order as the
  earlier tool, plain labels and hints, selection order, unknown and duplicate
  keys rejected.
- `test/restrictions.test.mjs`: restriction definitions, empty selection,
  each restriction's Apple key set to `false`, the current `BuiltIn`
  automatic web filter keys, the full restrictions profile structure (UUIDs,
  identifiers, `PayloadRemovalDisallowed`) and XML round-trip.
- `test/mobileconfig.test.mjs`: Wi-Fi enrollment profile structure, NanoMDM
  enrollment profile structure (SCEP + MDM payloads, tunnel URLs, topic,
  `SignMessage`, identity certificate link), bad tunnels/topics/challenges
  rejected, XML round-trip.
- `test/cloudconfig.test.mjs`: the exact CloudConfigurationDetails keys and
  values, defaults, mode-specific URL checks, GUID, unknown panes, plist
  round-trip, `buildAllFiles` output for both modes.
- `test/validation.test.mjs`: https-only URLs in NanoMDM mode, http or https
  LAN URLs in Wi-Fi mode, empty input, credentials, bad URLs, bad mode,
  organization name and optional email, GUID check.
- `test/nanomdm.test.mjs`: the NanoMDM steps (Apple portal, free Apple ID, no
  paid developer account, https tunnel, USB supervision, Mac on and online,
  the optional push certificate with a local placeholder topic),
  the remote dashboard step with the exact port 8787 tunnel commands and
  PIN, no third-party MDM services named, tunnel URL check, push topic
  check, enrollment and SCEP URLs from the tunnel.

**Python: 103 tests**

- `test/test_server.py`: page and static file serving (and that the old
  third-party provider list is gone), blocked non-public paths, `/api/info`
  LAN URL and port, publish then serve both `.mobileconfig` files with
  `application/x-apple-aspen-config`, publish validation, published
  CloudConfigurationDetails, MDM check-in and command poll answered with an
  empty plist and logged, phone API error paths when usbmuxd is not
  available, NanoMDM status (with the local placeholder topic) and action
  errors before install, tunnel validation and check error, webhook events
  and DeviceInformation results, unknown API routes, and remote access: the
  login page for tunnel requests, 401 for APIs and `app.js` before the PIN,
  403 and plain errors for local-only routes, stripped remote status and info,
  remote device actions needing the page header, logout and PIN changes
  ending sessions, and tunnel header or non-localhost `Host` detection,
  the new USB supervision endpoint (409 before Build files, current-build
  CloudConfigurationDetails bytes passed to the helper, the confirm flag,
  and the plain lines returned to the page), and the USB checkbox on the
  page.
- `test/test_auth.py`: PIN format (6 to 12 ASCII digits), only a PBKDF2 hash
  and salt are stored (never the PIN, file mode 600), changing/removing needs
  the current PIN, sessions expire after idle time and after the maximum age,
  tokens are random and can be deleted, PIN changes clear sessions, and the
  wrong-PIN lock-out counts per client, doubles up to 15 minutes and resets.
- `test/test_phone.py`: fake usbmuxd and fake iPhone over a local socket (no
  TLS, no real phone): usbmux 16-byte little-endian header, device list with
  Network (Wi-Fi) connection, ReadPairRecord, lockdown length-prefixed
  framing, QueryType / GetValue / StartSession / StartService flow, profile
  list, InstallProfile sends the profile bytes, SetCloudConfiguration sends
  the dictionary and reads it back, plist checks, plain errors for a missing
  usbmuxd socket, an unknown device ID and a missing profile.
- `test/test_nanomdm.py`: platform tags and release URLs, tunnel address
  check, command plists, install from paths and from zip downloads, openssl
  CSR making, PEM/DER push certificate and key checks, push certificate
  upload to a fake NanoMDM API, webhook enrollment and DeviceInformation /
  ProfileList / InstallProfile flows, a local placeholder topic when there is
  no push certificate (saved, reused, replaced by a real certificate),
  commands queued with a plain "waits for the next check-in" message when the
  Apple push fails or is not set up, proxy routing (`/enroll`, `/scep`, `/mdm` forwarded; `/v1/...` never
  forwarded).
- `test/test_server_usb.py` (3 tests): the USB page text, confirm box and the
  two buttons, the `/api/phone/supervise` endpoint (409 before Build files,
  current-build CloudConfigurationDetails bytes, the confirm flag, the
  supervise-only flag, plain lines returned), and the PIN gate for remote
  requests.
- `test/test_usb_supervise.py` (27 tests): the one USB step with a fake
  iPhone backend: safety stop before any device call when the box is not
  checked, refusal for a locked iPhone and a wrong iOS version, pairing when
  needed and again after the restart, the small backup holding the exact
  current FamiliOS plist and not an old tunnel address, the restore and
  SetCloudConfiguration payload, the GetCloudConfiguration read-back, retry
  and timeout after the restart, already-supervised handling, every line
  starting with `OK:`, `ERROR:`, `STEP`, `NEXT:` or `RESULT:`, the log file
  on the Mac, and the restore command with no `--system` flag. It also covers
  the restore error paths: a restore error with the iPhone in the setup
  screens continues to SetCloudConfiguration, while a restore error with the
  iPhone still in normal mode, unknown state or not connected fails before
  SetCloudConfiguration; a clean restore still continues. The supervision-only
  path skips the backup and the restore, needs the confirm box, pairs if
  needed, applies the same refusals, sends SetCloudConfiguration and reads it
  back.
- Not run here: the real NanoMDM and SCEP programs (the tests use fake local
  servers for their APIs).

### Not tested (needs the real Mac and iPhone)

- The helper downloading and running the real NanoMDM and SCEP programs on a
  Mac, and the real SCEP enrollment from an iPhone.
- A real Apple push certificate upload with a free Apple ID and a real APNs
  push to the iPhone.
- A real Cloudflare Tunnel or Tailscale HTTPS tunnel from the helper's check
  to an iPhone.
- A real iPhone enrolling in NanoMDM through the tunnel and receiving
  DeviceInformation, ProfileList and InstallProfile commands.
- A real `SetCloudConfiguration` / partial restore with a
  CloudConfigurationDetails.plist built by this page, and the "owned by"
  and enrollment flow on the phone.
- The iPhone downloading the Wi-Fi mode enrollment profile over http and
  accepting the MDM payload without https or an APNs-certificate topic.
- Phone controls with a real iPhone: usbmuxd Wi-Fi device listing, the real
  pairing record, the TLS upgrade in Python, MCInstall on the phone, and the
  Install prompt. The tests use a non-TLS fake phone.
- Installing `familios-restrictions.mobileconfig` on a real supervised iPhone
  and checking each restriction takes effect.
- A real Cloudflare Tunnel or Tailscale tunnel pointed at port 8787 and a
  real manager iPhone opening the dashboard in Safari, including VoiceOver
  reading of the remote page and the PIN page.
- A real remote session lasting 30 minutes idle or 12 hours, and a real
  wrong-PIN lock-out over a tunnel. The tests use short timers and a local
  server.
- The tunnel headers assumed for remote detection (`X-Forwarded-For`,
  `Cf-Connecting-Ip`, `Forwarded`, `Tailscale-User-Login`, and `Host`) with the
  real tunnel programs. If a tunnel forwards none of them, requests with a
  remote `Host` name are still treated as remote.
- The real USB supervision run from the page: connecting a real iPhone on
  iOS 27, pairing, making the iOS 27 small backup with the current
  `CloudConfigurationDetails.plist`, `idevicebackup2 restore --skip-apps
  --remove --reboot`, pairing again in setup, `SetCloudConfiguration`, the
  `GetCloudConfiguration` read-back, and the setup screen flow. The mock
  tests cover the helper logic only; this needs Andrew's Mac and iPhone.
- Installing `pymobiledevice3==11.85.0` in the private environment from the
  Mac helper and running `idevicebackup2` from that environment.

## Privacy and security

- No third-party MDM services, no analytics, no external scripts, no fonts
  from the internet. The page works offline on the Mac after the NanoMDM
  programs are installed.
- The helper downloads two official release zips from GitHub only when you
  select **Install NanoMDM programs**: NanoMDM and MicroMDM's SCEP server.
- The only outbound links are to the Apple Push Certificates Portal, NanoMDM's
  GitHub page, and the Cloudflare Tunnel and Tailscale help pages. You open
  them yourself.
- No accounts: no Apple ID, password or Apple secret is requested or stored.
  The helper generates a random NanoMDM API key and SCEP challenge and keeps
  them in `familios/data/nanomdm/state.json`.
- The NanoMDM API listens on `127.0.0.1` only and is never forwarded through
  the local proxy or the tunnel. The tunnel reaches only the two profiles,
  `/scep` and `/mdm`.
- Remote dashboard: the PIN is stored only as a PBKDF2-HMAC-SHA256 hash
  with a random salt in `familios/data/auth.json` (mode 600). Sessions are
  random in-memory tokens, so they end when the helper stops. Wrong PINs are
  rate limited. No Apple ID or password is involved in the PIN gate. From
  another phone, server setup, the push certificate, the tunnel address and
  Build files are blocked, and the NanoMDM status is stripped of the SCEP
  challenge, paths, logs, events and state. The dashboard tunnel is separate
  from the NanoMDM tunnel (port 19100).
- Browser settings (organization details, choices, tunnel address) are in
  `localStorage` for this browser only. Files written on disk are the
  published profiles and CloudConfigurationDetails in `familios/data/`, and
  the NanoMDM programs, CA, storage, key, CSR, logs and state in
  `familios/data/nanomdm/`.
- The helper listens on your local network so the iPhone can reach it in
  Wi-Fi mode. Stop it with Control-C when you are done.

## Troubleshooting

- **"The Mac helper is not running on this page"**: start `python3 server.py`
  in the `familios` folder, then reload the page. The helper status turns to
  "The Mac helper is running..." and fills in the URL.
- **"This Mac has no Wi-Fi network address"**: connect the Mac to Wi-Fi and
  reload. Without a LAN address the helper can only use `127.0.0.1`, which the
  iPhone cannot reach.
- **The iPhone cannot reach the helper (Wi-Fi mode)**: check that the Mac and
  iPhone are on the same Wi-Fi network, allow incoming connections when macOS
  asks, and try opening the LAN URL in Safari on the iPhone.
- **"The NanoMDM programs are not installed yet"**: select **Install NanoMDM
  programs**. If the download fails, download the NanoMDM and SCEP release
  zips from GitHub yourself, unzip them, and type the program file paths under
  "Use program files you downloaded yourself".
- **"The local tunnel port 19100 is busy"**: another program uses port 19100.
  Stop it, then select Start NanoMDM again.
- **NanoMDM did not start**: the NanoMDM status output shows the error and the
  log lines are in `familios/data/nanomdm/logs/nanomdm.log` and
  `scepserver.log`.
- **Tunnel check fails**: make sure the tunnel program is still running and
  forwards to `http://127.0.0.1:19100`. Cloudflare quick tunnel addresses
  change each time you start them; save the new address.
- **"NanoMDM has no push topic yet"**: you do not need a push certificate.
  Select **Start NanoMDM** (step 1). The helper then makes a local placeholder
  push topic and saves it in the state file, and Build files works. To use a
  real certificate instead, make the CSR, upload it at
  identity.apple.com/pushcert, then give NanoMDM the certificate and key
  files (step 2). It replaces the placeholder topic.
- **"The private key has a password"**: NanoMDM needs a key without a
  password. Make a new key and CSR with the helper, or remove the password
  with `openssl rsa -in key.pem -out newkey.pem` and use `newkey.pem`.
- **The iPhone does not show up in the phone list**: check that NanoMDM is
  running, the tunnel check passed, the iPhone finished enrolling, and the
  phone is unlocked and online. Select **Refresh phone list**.
- **Commands do not arrive**: the Mac must be on and online, NanoMDM must be
  running, the tunnel must be up, and the iPhone must reach the tunnel
  address. Commands wait in NanoMDM until the iPhone connects.
- **"Remote access is not set up yet. Set a PIN in Settings on the Mac first."**: on the Mac, open `http://localhost:8787`, go to **Settings on the Mac**, save a PIN, then reload the login page on the phone.
- **"Too many wrong PINs. Wait … seconds"**: wait for the lock-out to end (5 minutes at first, up to 15 minutes), then enter the correct PIN.
- **The phone shows "The Mac helper could not be reached"**: the Mac must stay on and online, and the tunnel to port 8787 must be running. Check the tunnel in Terminal, then reload the page on the phone.
- **"usbmuxd is not running"**: this is expected on Linux/Windows test
  machines. On the Mac, usbmuxd starts with the system. Reconnect the iPhone
  and unlock it.
- **"This Mac has no pairing record for this iPhone"**: connect the iPhone by
  cable, unlock it, tap Trust, then turn on Sync with this iPhone over Wi-Fi
  in Finder.
- **"The pairing record was refused"**: the iPhone was reset or paired with
  another Mac. Connect it by cable, unlock it, tap Trust again.
- **Nothing happens on Build files**: check the field error and the Build
  status log. Errors start with `ERROR:`.

## Files

```text
familios/
  index.html               the accessible dashboard page
  login.html               the self-contained PIN page shown to remote devices
  auth.py                  PIN hash, sessions and wrong-PIN rate limit for remote access
  server.py                Mac helper: static page, publish, enrollment files, MDM answers, phone API, NanoMDM API, remote PIN gate
  phone.py                 phone bridge: usbmuxd, lockdown, TLS, MCInstall, SetCloudConfiguration
  usb_supervise.py         USB supervision flow for the page: check, pair, backup, restore (or supervise-only), SetCloudConfiguration, read-back, plain log
  supv/                    supervisor package: iOS 27 small backup, idevicebackup2 restore, pymobiledevice3 helper, MCInstall retry, plain reporter
  nanomdm.py               NanoMDM manager: programs, SCEP CA, local proxy, push cert, tunnel check, webhook, commands
  css/style.css            simple, high-contrast styles
  js/
    app.js                 form behaviour, mode switch, build, downloads, NanoMDM steps, phone list, phone controls, remote view, PIN settings
    build.js               builds all output files from the form
    cloudconfig.js         CloudConfigurationDetails dictionary + plist
    mobileconfig.js        Wi-Fi and NanoMDM enrollment profiles, restrictions profile
    restrictions.js        restriction definitions and payload builders
    skipsetup.js           the 30 setup panes with plain labels and hints
    nanomdm.js             NanoMDM steps, Apple portal link, tunnel and push topic checks
    validation.js          enrollment URL, organization and GUID checks
    plist.js               XML plist builder and parser (no dependencies)
    bytes.js               byte, base64 and UUID helpers
  test/                    Node tests (*.test.mjs) and Python tests (test_*.py), including test_auth.py
  package.json             scripts: start, test
  data/                    created at run time: published files and data/nanomdm/ (not tracked)
```

The separate supervisor tool is merged into FamiliOS in `supv/`; the page's
**Supervise iPhone by USB** and **Send supervision setting only (phone is in
setup)** buttons run it. The real USB run is not tested in
the cloud workspace. `webusb-supervise/` is not part of FamiliOS and is not
needed for the page's USB step.
