#!/usr/bin/env python3
"""One USB supervision step for the FamiliOS page.

The page button asks the local Mac helper. The helper runs the merged
supervisor steps over USB and returns plain VoiceOver-style lines. Every line
starts with OK:, ERROR:, STEP, NEXT: or RESULT: and also goes to a plain text
log in ~/Downloads/supervisor/.

Safety rules (same as the supervisor tool):
  - It asks to turn off Find My and make a full backup, and it stops before
    the restore until the page confirms.
  - It refuses a locked, untrusted or wrong-iOS iPhone.
  - It never asks for an Apple ID password or a passcode on the Mac.
  - It never erases the iPhone. The restore command has no --system flag.
  - The partial restore uses the CloudConfigurationDetails.plist from the
    current FamiliOS build, so ConfigurationURL is never stale.
"""

from __future__ import annotations

import plistlib
import time
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

from supv import backup as backup_mod
from supv.device import MacBackend
from supv.errors import DeviceError, ErrorCode, describe_error
from supv.mcinstall import (
    RetryPolicy,
    configuration_is_supervised,
    parse_reply,
    supervise_with_retry,
)
from supv.report import clean_text, make_log_path
from supv.settings import Paths

ALLOWED_PREFIXES = ("OK:", "ERROR:", "STEP ", "NEXT:", "RESULT:")

SUPERVISE_BUTTON = "Supervise iPhone by USB"
SUPERVISE_ONLY_BUTTON = "Send supervision setting only (phone is in setup)"

SAFETY_LINES = (
    "Before this helper changes anything on the iPhone, do these things on the iPhone:",
    "1. Turn off Find My. Open Settings, tap your name, tap Find My, tap Find My iPhone, then turn it off.",
    "2. Make a full backup. Use Finder on this Mac or iCloud. Keep the backup until you know everything is fine.",
    "3. Keep the USB cable connected until this helper says it is done.",
)

NO_SECRETS_LINE = (
    "This helper never asks for your Apple ID password or your passcode on this Mac. "
    "Type them on the iPhone only."
)


def parse_ios_version(version: str) -> tuple:
    parts = []
    for piece in str(version).strip().split("."):
        digits = "".join(ch for ch in piece if ch.isdigit())
        if digits == "":
            break
        parts.append(int(digits))
    if not parts:
        raise ValueError(f"Cannot read an iOS version from {version!r}")
    return tuple(parts)


def check_ios_supported(version: str) -> tuple:
    """Only iOS 27.x is supported by the tested no-erase method."""
    try:
        parts = parse_ios_version(version)
    except ValueError:
        return False, f"The iOS version could not be read: {version!r}. This helper supports iOS 27.x only."
    major = parts[0]
    if major == 27:
        return True, f"iOS {version} is supported."
    if major >= 28:
        return False, f"iOS {version} is not supported. iOS 28 and later are not supported by the no-erase method."
    return False, (
        f"iOS {version} is not supported by this helper. This helper uses the iOS 27 method. "
        "Phones on iOS 26 and earlier need a different method."
    )


class LineReporter:
    """Collects plain lines for the page and writes the same lines to the log."""

    def __init__(self, log_path: Path):
        self.log_path = Path(log_path)
        self.lines: list[str] = []
        self._step = 0
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self._log = open(self.log_path, "a", encoding="utf-8")

    def _write(self, text: str) -> None:
        value = clean_text(text)
        self.lines.append(value)
        self._log.write(value + "\n")
        self._log.flush()

    def line(self, text: str = "") -> None:
        # Raw lines are not used by the page flow. Keep a safe prefix anyway.
        if not str(text).strip():
            return
        self.next(text)

    def step(self, number_or_text, text: Optional[str] = None) -> None:
        # Number steps in order for the page, whatever number the caller gave.
        message = number_or_text if text is None else text
        self._step += 1
        self._write(f"STEP {self._step}: {message}")

    def ok(self, text: str) -> None:
        self._write("OK: " + text)

    def error(self, text: str) -> None:
        self._write("ERROR: " + text)

    def next(self, text: str) -> None:
        self._write("NEXT: " + text)

    def info(self, text: str) -> None:
        self.next(text)

    def warn(self, text: str) -> None:
        self.next(text)

    def todo(self, text: str) -> None:
        self.next(text)

    def tool(self, text: str) -> None:
        self.next("idevicebackup2 says: " + text)

    def title(self, text: str) -> None:
        self.step(text)

    def result_success(self, text: str) -> None:
        self._write("RESULT: SUCCESS. " + text)

    def result_failed(self, text: str) -> None:
        self._write("RESULT: FAILED. " + text)

    def result_refused(self, text: str) -> None:
        self._write("RESULT: REFUSED. " + text)

    def result_not_ready(self, text: str) -> None:
        self._write("RESULT: NOT READY. " + text)

    def result_action_needed(self, text: str) -> None:
        self._write("RESULT: ACTION NEEDED. " + text)

    def close(self) -> None:
        try:
            self._log.close()
        except OSError:
            pass


def _device_line(info) -> str:
    return (
        f'iPhone "{info.name or "unknown name"}" (model {info.product_type or "unknown"}), '
        f"iOS {info.product_version or 'unknown'}, build {info.build_version or 'unknown'}, "
        f"UDID {info.udid or 'unknown'}"
    )


def _result_status(lines: list[str]) -> str:
    for line in reversed(lines):
        if line.startswith("RESULT: SUCCESS"):
            return "success"
        if line.startswith("RESULT: REFUSED"):
            return "refused"
        if line.startswith("RESULT: NOT READY"):
            return "not_ready"
        if line.startswith("RESULT: ACTION NEEDED"):
            return "action_needed"
        if line.startswith("RESULT: FAILED"):
            return "failed"
    return "failed"


def _run_flow(
    reporter: LineReporter,
    cloud_plist_bytes,
    *,
    confirm: bool,
    paths: Paths,
    backend,
    timeout_seconds: float,
    sleep: Callable[[float], None],
    clock: Callable[[], float],
    supervise_only: bool = False,
) -> int:
    button = SUPERVISE_ONLY_BUTTON if supervise_only else SUPERVISE_BUTTON
    reporter.ok(f"Log file: {reporter.log_path}")

    if not cloud_plist_bytes:
        reporter.error("There is no CloudConfigurationDetails yet. Select Build files in Step 6 first.")
        reporter.result_not_ready("Nothing was changed on the iPhone.")
        return 2
    try:
        cloud = plistlib.loads(bytes(cloud_plist_bytes))
    except Exception as exc:
        reporter.error(f"CloudConfigurationDetails is not a valid plist: {exc}")
        reporter.result_not_ready("Select Build files in Step 6 again. Nothing was changed on the iPhone.")
        return 2
    if not isinstance(cloud, dict):
        reporter.error("CloudConfigurationDetails is not a dictionary.")
        reporter.result_not_ready("Select Build files in Step 6 again. Nothing was changed on the iPhone.")
        return 2
    if cloud.get("IsSupervised") is not True:
        reporter.error("CloudConfigurationDetails must have IsSupervised true.")
        reporter.result_not_ready("Select Build files in Step 6 again. Nothing was changed on the iPhone.")
        return 2
    url = cloud.get("ConfigurationURL")
    if not isinstance(url, str) or not url.startswith("https://"):
        reporter.error(
            "CloudConfigurationDetails must have an https ConfigurationURL. Select Build files again in NanoMDM mode."
        )
        reporter.result_not_ready("Nothing was changed on the iPhone.")
        return 2
    reporter.ok(
        "Using the CloudConfigurationDetails.plist from the current Step 6 build. "
        f"ConfigurationURL is {url}."
    )

    reporter.step("Safety check before any change.")
    for line in SAFETY_LINES:
        reporter.next(line)
    reporter.next(NO_SECRETS_LINE)
    if not confirm:
        reporter.next("On the page, check the box: I turned off Find My and made a full backup.")
        reporter.next(f"Then select {button} again.")
        reporter.result_action_needed("Nothing was changed on the iPhone. Confirm the safety steps first.")
        return 2
    reporter.ok("You confirmed Find My is off and a full backup is made.")

    if backend is None:
        backend = MacBackend(paths, notify=reporter.info)

    reporter.step("Looking for the iPhone over USB.")
    try:
        info = backend.info()
    except DeviceError as error:
        reporter.error(f"Could not read the iPhone: {describe_error(error)}")
        reporter.next(f"Connect the iPhone with a USB cable and unlock it. Then select {button} again.")
        reporter.result_failed("No iPhone could be read over USB. Nothing was changed.")
        return 1
    reporter.ok(f"Found {_device_line(info)}")

    reporter.step("Checking the iOS version.")
    supported, reason = check_ios_supported(info.product_version)
    if not supported:
        reporter.error(reason)
        reporter.result_refused("This iPhone is not supported. Nothing was changed.")
        return 1
    reporter.ok(reason)

    reporter.step("Checking whether this Mac is trusted by the iPhone.")
    if info.paired:
        reporter.ok("This Mac is trusted by the iPhone.")
    else:
        reporter.step("Pairing this Mac with the iPhone.")
        reporter.next("On the iPhone: tap Trust, then type your passcode on the iPhone only.")
        try:
            info = backend.pair(timeout=90)
        except DeviceError as error:
            reporter.error(f"Pairing failed: {describe_error(error)}")
            reporter.result_failed(
                "The iPhone is not paired. Nothing was changed. "
                f"Tap Trust on the iPhone, then select {button} again."
            )
            return 1
        if not info.paired:
            reporter.error("This Mac is not trusted by the iPhone yet.")
            reporter.result_failed("The iPhone is not paired. Nothing was changed.")
            return 1
        reporter.ok("Pairing finished. This Mac is trusted by the iPhone.")

    reporter.step("Checking the lock state and passcode.")
    if info.locked:
        reporter.error("The iPhone is locked with its passcode.")
        reporter.next(
            "Type your passcode on the iPhone to unlock it. "
            "This helper never asks for your passcode on the Mac."
        )
        reporter.result_refused("Nothing was changed. Unlock the iPhone first.")
        return 1
    reporter.ok("The iPhone is unlocked. The passcode is typed on the iPhone only.")

    reporter.step("Reading the current supervision state.")
    try:
        reply = parse_reply(backend.get_cloud_configuration())
        if not reply.acknowledged:
            raise DeviceError(ErrorCode.SERVICE_FAILED, reply.error_text())
        existing = reply.cloud_configuration
    except DeviceError as error:
        reporter.error(f"Could not read the supervision state: {describe_error(error)}")
        reporter.result_failed("The supervision step must read the current state first. Nothing was changed.")
        return 1
    if configuration_is_supervised(existing):
        reporter.ok("Supervision is ON already.")
        reporter.result_success("The iPhone is already supervised. Nothing was changed.")
        reporter.next(
            "The iPhone enrolls through the tunnel address in its current cloud configuration. "
            "To change the tunnel address, save it, select Build files, and send the new configuration again."
        )
        return 0
    reporter.ok("Supervision is OFF. The USB supervision step continues.")

    if supervise_only:
        reporter.step("Skipping the backup and the restore. The iPhone is already in the setup screens.")
        reporter.ok("This run does not make a backup or restore. The iPhone is already in the setup screens.")
        reporter.next(
            "On the iPhone: stay on the setup screen, for example on the Restore Completed screen. "
            "Do NOT tap Continue yet."
        )
        reporter.next("Keep the USB cable connected.")
    else:
        reporter.step("Making the small backup with the current CloudConfigurationDetails.plist.")
        timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        backup_root = Path(paths.logs_dir) / f"backup-{timestamp}"
        if backup_root.exists():
            backup_root = Path(paths.logs_dir) / f"backup-{timestamp}-{int(time.time() * 1000) % 1000}"
        try:
            backup_mod.write_backup(
                backup_root,
                info.udid,
                device_manifest=info.manifest(),
                cloud_configuration_plist=bytes(cloud_plist_bytes),
            )
            problems = backup_mod.verify_backup(backup_root, info.udid)
            file_id = backup_mod.backup_file_id(backup_mod.DOMAIN, backup_mod.DETAILS_REL_PATH)
            payload_path = backup_root / info.udid / file_id[:2] / file_id
            if payload_path.read_bytes() != bytes(cloud_plist_bytes):
                problems.append("the backup does not hold the current FamiliOS CloudConfigurationDetails.plist")
        except Exception as error:  # noqa: BLE001 - report the exact error and stop
            reporter.error(f"Could not make the backup: {type(error).__name__}: {error}")
            reporter.result_failed("The backup was not made. Nothing was changed on the iPhone.")
            return 1
        if problems:
            for problem in problems:
                reporter.error(f"Backup check failed: {problem}")
            reporter.result_failed("The backup is not valid. Nothing was changed on the iPhone.")
            return 1
        reporter.ok(f"The small backup is ready at: {backup_root}")

        reporter.step(
            "Restoring the small backup without system files. "
            "This puts the iPhone into the setup screens and keeps your data."
        )
        reporter.next("The iPhone will restart by itself. Keep the USB cable connected. Do not open Finder.")
        restore_error = None
        try:
            backend.restore(backup_root, info.udid, on_line=reporter.tool)
        except DeviceError as error:
            restore_error = describe_error(error)
            reporter.error(f"idevicebackup2 reported a restore error: {restore_error}")
        if restore_error is None:
            reporter.ok("Restore finished. The iPhone will restart now.")
        else:
            reporter.step("Checking where the iPhone is after the restore error.")
            reporter.next(
                "idevicebackup2 often prints a restore error at the end because the iPhone restarts and "
                "disconnects during the reboot. The helper now asks the iPhone for its state."
            )
            try:
                after = backend.info()
            except DeviceError as error:
                reporter.error(f"Could not read the iPhone after the restore: {describe_error(error)}")
                reporter.result_failed(
                    "The restore did not finish and the iPhone could not be read. "
                    f"Keep the USB cable connected, then select {button} again."
                )
                return 1
            if after.setup_mode is True:
                reporter.ok(
                    "The iPhone is connected over USB and is in the setup screens. "
                    "The restore worked even though idevicebackup2 printed an error."
                )
                reporter.next("The helper continues with SetCloudConfiguration.")
            else:
                if after.setup_mode is False:
                    reporter.error(
                        "The iPhone is still in normal mode. The restore did not put it into the setup screens."
                    )
                else:
                    reporter.error(
                        "The helper cannot tell whether the iPhone is in the setup screens or in normal mode."
                    )
                reporter.result_failed(
                    "The restore failed and the iPhone is not in the setup screens. "
                    "Do not send the supervision setting yet. "
                    f"Fix the error above and select {button} again."
                )
                return 1
    reporter.next("On the iPhone: wait for the restart. It can take a few minutes. Keep the cable connected.")
    reporter.next('On the iPhone: press the Home button or swipe up on the "Press home to upgrade" screen.')
    reporter.next("On the iPhone: type your passcode on the iPhone.")
    reporter.next("On the iPhone: if it asks to trust this Mac, tap Trust, then type your passcode on the iPhone.")
    reporter.next('On the iPhone: stop on the "Restore Completed" screen. Do NOT tap Continue yet.')
    reporter.next(
        "The helper now sends SetCloudConfiguration by itself. "
        "Keep the iPhone on that screen and keep the cable connected."
    )

    reporter.step(f"Sending SetCloudConfiguration with IsSupervised true and ConfigurationURL {url}.")
    config = dict(cloud)
    outcome = supervise_with_retry(
        backend,
        lambda existing: dict(config),
        reporter,
        policy=RetryPolicy(timeout_seconds=timeout_seconds, pair_wait_seconds=90),
        clock=clock,
        sleep=sleep,
    )
    if not outcome.success:
        reporter.result_failed(outcome.message)
        reporter.next("Keep the USB cable connected and the iPhone on the setup screen.")
        reporter.next(f"Then select {button} again.")
        return 1
    if outcome.already_supervised:
        reporter.ok("The iPhone was already supervised.")
    reporter.result_success(
        f"Supervision is ON. GetCloudConfiguration shows IsSupervised=true. "
        f"Finished in {outcome.attempts} attempt(s)."
    )
    reporter.next(
        "On the iPhone: tap Continue if you see the Restore Completed screen. "
        "If it goes to the Home screen by itself, that is fine."
    )
    reporter.next("On the iPhone: turn Find My back on. Open Settings, tap your name, tap Find My, tap Find My iPhone.")
    reporter.next("The iPhone may ask for your Apple Account password one time. Type it on the iPhone only.")
    reporter.next(
        f"The iPhone downloads the enrollment profile from {url} and enrolls in NanoMDM. "
        "It shows up in the phone list below. Keep NanoMDM and the tunnel running."
    )
    return 0


def run(
    cloud_plist_bytes,
    *,
    confirm: bool = False,
    paths: Optional[Paths] = None,
    backend=None,
    timeout_seconds: float = 180.0,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    supervise_only: bool = False,
) -> dict:
    """Run the USB supervision step and return plain lines for the page."""
    paths = paths or Paths.for_home()
    try:
        paths.logs_dir.mkdir(parents=True, exist_ok=True)
        log_path = make_log_path(paths.logs_dir)
        reporter = LineReporter(log_path)
    except OSError as error:
        lines = [
            f"ERROR: Could not make the log file: {error}",
            "RESULT: FAILED. Nothing was changed on the iPhone.",
        ]
        return {"ok": False, "status": "failed", "lines": lines, "logPath": None, "message": lines[-1]}
    try:
        _run_flow(
            reporter,
            cloud_plist_bytes,
            confirm=confirm,
            paths=paths,
            backend=backend,
            timeout_seconds=timeout_seconds,
            sleep=sleep,
            clock=clock,
            supervise_only=supervise_only,
        )
    except Exception as error:  # noqa: BLE001 - last resort: plain line, details in the log
        reporter.error(f"Unexpected error: {type(error).__name__}: {error}")
        reporter.result_failed("The USB supervision step stopped with an unexpected error. The exact error is in the log file.")
    finally:
        reporter.close()
    lines = list(reporter.lines)
    status = _result_status(lines)
    return {
        "ok": status == "success",
        "status": status,
        "lines": lines,
        "logPath": str(reporter.log_path),
        "message": lines[-1] if lines else "",
    }
