"""Mock tests for the FamiliOS one-button USB supervision flow.

No USB device, no real iPhone and no pymobiledevice3 are used. The tests cover
the helper flow, the safety rules, the current-build CloudConfigurationDetails
plist in the backup and the SetCloudConfiguration payload, and the plain log.
"""

import plistlib
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import usb_supervise  # noqa: E402
from supv import backup as backup_mod  # noqa: E402
from supv.errors import DeviceError, ErrorCode  # noqa: E402
from supv.settings import Paths  # noqa: E402
from supv_fakes import FakeBackend, FakeClock, ack  # noqa: E402

URL = "https://random.trycloudflare.com/enroll/enrollment.mobileconfig"
UDID = "00008101-TESTUDID"
ALLOWED_PREFIXES = ("OK:", "ERROR:", "STEP ", "NEXT:", "RESULT:")


def cloud_bytes(url=URL, organization="Andrew's iPhone"):
    return plistlib.dumps(
        {
            "IsSupervised": True,
            "AllowPairing": True,
            "ConfigurationSource": 2,
            "IsMandatory": True,
            "IsMultiUser": False,
            "IsMDMUnremovable": True,
            "OrganizationName": organization,
            "OrganizationMagic": "11111111-2222-4333-8444-555555555555",
            "ConfigurationURL": url,
            "SkipSetup": ["RestoreCompleted", "Welcome"],
        },
        fmt=plistlib.FMT_XML,
    )


class UsbSuperviseTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.paths = Paths.for_home(Path(self.tmp.name))
        self.clock = FakeClock()

    def run_step(self, backend=None, cloud=None, confirm=True, timeout_seconds=20.0, supervise_only=False):
        return usb_supervise.run(
            cloud_bytes() if cloud is None else cloud,
            confirm=confirm,
            paths=self.paths,
            backend=backend or FakeBackend(),
            timeout_seconds=timeout_seconds,
            sleep=self.clock.sleep,
            clock=self.clock.clock,
            supervise_only=supervise_only,
        )

    def backup_payload(self, backup_root):
        file_id = backup_mod.backup_file_id(backup_mod.DOMAIN, backup_mod.DETAILS_REL_PATH)
        return backup_root / UDID / file_id[:2] / file_id


class SafetyAndInputTests(UsbSuperviseTestCase):
    def test_every_line_uses_a_voiceover_prefix(self):
        result = self.run_step(confirm=False)
        self.assertTrue(result["lines"])
        for line in result["lines"]:
            self.assertTrue(line.startswith(ALLOWED_PREFIXES), line)

    def test_without_confirm_it_stops_before_any_device_call(self):
        backend = FakeBackend()
        result = self.run_step(backend=backend, confirm=False)
        self.assertFalse(result["ok"])
        self.assertEqual(result["status"], "action_needed")
        self.assertEqual(backend.calls, [])
        self.assertEqual(list(self.paths.logs_dir.glob("backup-*")), [])
        out = "\n".join(result["lines"])
        self.assertIn("Turn off Find My", out)
        self.assertIn("Make a full backup", out)
        self.assertIn("never asks for your Apple ID password", out)
        self.assertIn("never asks for your Apple ID password or your passcode on this Mac", out)
        self.assertIn("RESULT: ACTION NEEDED.", out)
        self.assertIn("I turned off Find My and made a full backup", out)

    def test_no_cloud_configuration_is_not_ready(self):
        result = self.run_step(cloud=b"")
        self.assertFalse(result["ok"])
        self.assertEqual(result["status"], "not_ready")
        self.assertIn("Select Build files in Step 6", "\n".join(result["lines"]))

    def test_bad_plist_and_http_url_are_not_ready(self):
        result = self.run_step(cloud=b"not a plist")
        self.assertEqual(result["status"], "not_ready")
        result = self.run_step(cloud=plistlib.dumps({"IsSupervised": False, "ConfigurationURL": URL}))
        self.assertEqual(result["status"], "not_ready")
        result = self.run_step(
            cloud=plistlib.dumps({"IsSupervised": True, "ConfigurationURL": "http://x.example/e.mobileconfig"})
        )
        self.assertEqual(result["status"], "not_ready")
        self.assertIn("https ConfigurationURL", "\n".join(result["lines"]))

    def test_log_file_is_kept_on_the_mac_and_matches_the_lines(self):
        result = self.run_step()
        log_path = Path(result["logPath"])
        self.assertEqual(log_path.parent, self.paths.logs_dir)
        self.assertEqual(log_path.name.startswith("supervisor-"), True)
        self.assertEqual(log_path.read_text(encoding="utf-8"), "\n".join(result["lines"]) + "\n")


class FullFlowTests(UsbSuperviseTestCase):
    def test_one_step_runs_backup_restore_set_and_readback(self):
        backend = FakeBackend()
        backend.restore_lines = ["Reading Info.plist from backup.", "[==== ] 10% ...", "Restore Successful."]
        result = self.run_step(backend=backend)
        out = "\n".join(result["lines"])
        self.assertTrue(result["ok"], out)
        self.assertEqual(result["status"], "success")
        for line in result["lines"]:
            self.assertTrue(line.startswith(ALLOWED_PREFIXES), line)

        # The small backup holds the exact current FamiliOS plist.
        self.assertEqual(len(backend.restores), 1)
        backup_root, udid = backend.restores[0]
        self.assertEqual(udid, UDID)
        self.assertEqual(self.backup_payload(backup_root).read_bytes(), cloud_bytes())
        self.assertEqual(backup_mod.verify_backup(backup_root, udid), [])

        # SetCloudConfiguration sends the current build dictionary and reads back.
        self.assertEqual(len(backend.sent_configs), 1)
        sent = backend.sent_configs[0]
        self.assertIs(sent["IsSupervised"], True)
        self.assertEqual(sent["ConfigurationURL"], URL)
        self.assertEqual(sent["OrganizationName"], "Andrew's iPhone")
        self.assertNotIn("SupervisorHostCertificates", sent)
        self.assertEqual(backend.calls.count("set"), 1)
        self.assertGreaterEqual(backend.calls.count("get"), 2)

        # Plain instructions for the iPhone screen.
        for text in (
            "tap Trust, then type your passcode on the iPhone.",
            "Restore Completed",
            "Do NOT tap Continue yet",
            "tap Continue",
            "turn Find My back on",
            "Type it on the iPhone only",
        ):
            self.assertIn(text, out)
        self.assertIn("without system files", out)
        self.assertIn("RESULT: SUCCESS.", out)
        self.assertIn("GetCloudConfiguration shows IsSupervised=true", out)
        self.assertNotIn("--system", out)

    def test_backup_and_sent_config_follow_a_changed_tunnel_address(self):
        old = cloud_bytes("https://old-name.trycloudflare.com/enroll/enrollment.mobileconfig")
        new_url = "https://new-name.trycloudflare.com/enroll/enrollment.mobileconfig"
        new = cloud_bytes(new_url)
        self.assertNotEqual(old, new)
        backend = FakeBackend()
        result = self.run_step(backend=backend, cloud=new)
        self.assertTrue(result["ok"], "\n".join(result["lines"]))
        backup_root, _ = backend.restores[0]
        self.assertEqual(self.backup_payload(backup_root).read_bytes(), new)
        self.assertNotEqual(self.backup_payload(backup_root).read_bytes(), old)
        self.assertEqual(backend.sent_configs[0]["ConfigurationURL"], new_url)
        self.assertIn(new_url, "\n".join(result["lines"]))

    def test_pairs_when_not_trusted(self):
        backend = FakeBackend(paired=False)
        result = self.run_step(backend=backend)
        self.assertTrue(result["ok"], "\n".join(result["lines"]))
        self.assertEqual(backend.pair_calls, 1)
        self.assertIn("tap Trust, then type your passcode on the iPhone only", "\n".join(result["lines"]))

    def test_refuses_locked_iphone_without_restore(self):
        backend = FakeBackend(locked=True)
        result = self.run_step(backend=backend)
        self.assertFalse(result["ok"])
        self.assertEqual(result["status"], "refused")
        self.assertEqual(backend.restores, [])
        self.assertEqual(backend.sent_configs, [])
        self.assertIn("ERROR: The iPhone is locked with its passcode.", "\n".join(result["lines"]))
        self.assertIn("RESULT: REFUSED.", "\n".join(result["lines"]))

    def test_refuses_wrong_ios_version(self):
        backend = FakeBackend(product_version="28.0")
        result = self.run_step(backend=backend)
        self.assertFalse(result["ok"])
        self.assertEqual(result["status"], "refused")
        self.assertEqual(backend.restores, [])
        self.assertIn("iOS 28.0 is not supported", "\n".join(result["lines"]))

    def test_no_iphone_connected_is_a_plain_failure(self):
        backend = FakeBackend()
        backend.info_error = DeviceError(ErrorCode.NOT_CONNECTED, "no device")
        result = self.run_step(backend=backend)
        self.assertFalse(result["ok"])
        self.assertEqual(result["status"], "failed")
        self.assertIn("ERROR: Could not read the iPhone:", "\n".join(result["lines"]))
        self.assertIn("RESULT: FAILED.", "\n".join(result["lines"]))

    def test_restore_error_but_iphone_in_setup_continues_to_set_cloud_configuration(self):
        backend = FakeBackend(setup_mode=True)
        backend.restore_error = DeviceError(ErrorCode.RESTORE_FAILED, "Restore Failed (Error Code 5).")
        result = self.run_step(backend=backend)
        out = "\n".join(result["lines"])
        self.assertTrue(result["ok"], out)
        self.assertEqual(result["status"], "success")
        self.assertIn("ERROR: idevicebackup2 reported a restore error: Restore Failed (Error Code 5).", out)
        self.assertIn("The iPhone is connected over USB and is in the setup screens.", out)
        self.assertIn("The helper continues with SetCloudConfiguration.", out)
        self.assertIn("RESULT: SUCCESS.", out)
        self.assertEqual(backend.calls.count("info"), 2)
        self.assertEqual(backend.calls.count("restore"), 1)
        self.assertEqual(backend.calls.count("set"), 1)
        self.assertEqual(backend.sent_configs[0]["ConfigurationURL"], URL)
        for line in result["lines"]:
            self.assertTrue(line.startswith(ALLOWED_PREFIXES), line)

    def test_restore_error_and_iphone_in_normal_mode_fails_before_set(self):
        backend = FakeBackend(setup_mode=False)
        backend.restore_error = DeviceError(ErrorCode.RESTORE_FAILED, "Restore Failed (Error Code 5).")
        result = self.run_step(backend=backend)
        out = "\n".join(result["lines"])
        self.assertFalse(result["ok"])
        self.assertEqual(result["status"], "failed")
        self.assertIn("ERROR: The iPhone is still in normal mode.", out)
        self.assertIn("RESULT: FAILED.", out)
        self.assertNotIn("set", backend.calls)

    def test_restore_error_and_unknown_state_fails_before_set(self):
        backend = FakeBackend()
        backend.restore_error = DeviceError(ErrorCode.RESTORE_FAILED, "Restore Failed (Error Code 5).")
        result = self.run_step(backend=backend)
        out = "\n".join(result["lines"])
        self.assertFalse(result["ok"])
        self.assertEqual(result["status"], "failed")
        self.assertIn("ERROR: The helper cannot tell whether the iPhone is in the setup screens", out)
        self.assertNotIn("set", backend.calls)

    def test_restore_error_and_iphone_not_connected_fails_before_set(self):
        backend = FakeBackend(setup_mode=True)
        backend.restore_error = DeviceError(ErrorCode.RESTORE_FAILED, "Restore Failed (Error Code 5).")
        backend.info_script = [backend.device, DeviceError(ErrorCode.NOT_CONNECTED, "still restarting")]
        result = self.run_step(backend=backend)
        out = "\n".join(result["lines"])
        self.assertFalse(result["ok"])
        self.assertEqual(result["status"], "failed")
        self.assertIn("ERROR: Could not read the iPhone after the restore:", out)
        self.assertIn("select Supervise iPhone by USB again", out)
        self.assertNotIn("set", backend.calls)

    def test_restore_clean_still_goes_to_set_cloud_configuration(self):
        backend = FakeBackend()
        backend.restore_lines = ["Restore Successful."]
        result = self.run_step(backend=backend)
        out = "\n".join(result["lines"])
        self.assertTrue(result["ok"], out)
        self.assertIn("OK: Restore finished. The iPhone will restart now.", out)
        self.assertNotIn("restore error", out)
        self.assertEqual(backend.calls.count("restore"), 1)
        self.assertEqual(backend.calls.count("set"), 1)
        self.assertEqual(backend.calls.count("info"), 1)

    def test_already_supervised_changes_nothing(self):
        backend = FakeBackend()
        backend.cloud_config = {"IsSupervised": True, "OrganizationName": "Andrew"}
        result = self.run_step(backend=backend)
        self.assertTrue(result["ok"], "\n".join(result["lines"]))
        self.assertEqual(result["status"], "success")
        self.assertEqual(backend.restores, [])
        self.assertEqual(backend.sent_configs, [])
        out = "\n".join(result["lines"])
        self.assertIn("OK: Supervision is ON already.", out)
        self.assertIn("The iPhone is already supervised. Nothing was changed.", out)

    def test_supervise_retries_after_the_restart(self):
        backend = FakeBackend()
        backend.get_script = [
            ack(None),
            DeviceError(ErrorCode.NOT_CONNECTED, "still restarting"),
            DeviceError(ErrorCode.NOT_CONNECTED, "still restarting"),
        ]
        result = self.run_step(backend=backend)
        self.assertTrue(result["ok"], "\n".join(result["lines"]))
        self.assertEqual(self.clock.sleeps, [1.0, 1.5])
        out = "\n".join(result["lines"])
        self.assertIn("NEXT: Not ready yet: The iPhone is not connected over USB, or it is restarting.", out)
        self.assertIn("Finished in 3 attempt(s).", out)
        steps = [line for line in result["lines"] if line.startswith("STEP ")]
        numbers = [int(line.split(":", 1)[0].split()[1]) for line in steps]
        self.assertEqual(numbers, list(range(1, len(numbers) + 1)))

    def test_supervise_pairs_again_after_the_restart(self):
        backend = FakeBackend(paired=False)
        backend.get_script = [ack(None), DeviceError(ErrorCode.NOT_PAIRED, "not paired")]
        result = self.run_step(backend=backend)
        self.assertTrue(result["ok"], "\n".join(result["lines"]))
        self.assertEqual(backend.pair_calls, 2)
        out = "\n".join(result["lines"])
        self.assertIn("OK: Pairing finished. The iPhone trusts this Mac again.", out)

    def test_supervise_timeout_is_a_plain_failure(self):
        backend = FakeBackend()
        backend.get_script = [ack(None)]
        backend.always["get"] = DeviceError(ErrorCode.NOT_CONNECTED, "no device")
        result = self.run_step(backend=backend, timeout_seconds=4.0)
        self.assertFalse(result["ok"])
        self.assertEqual(result["status"], "failed")
        out = "\n".join(result["lines"])
        self.assertIn("RESULT: FAILED. Gave up after", out)
        self.assertIn("select Supervise iPhone by USB again", out)

    def test_supervision_only_skips_backup_and_restore(self):
        backend = FakeBackend()
        result = self.run_step(backend=backend, supervise_only=True)
        out = "\n".join(result["lines"])
        self.assertTrue(result["ok"], out)
        self.assertEqual(result["status"], "success")
        self.assertEqual(backend.restores, [])
        self.assertEqual(list(self.paths.logs_dir.glob("backup-*")), [])
        self.assertEqual(backend.calls.count("set"), 1)
        self.assertEqual(backend.sent_configs[0]["IsSupervised"], True)
        self.assertEqual(backend.sent_configs[0]["ConfigurationURL"], URL)
        self.assertIn("Skipping the backup and the restore.", out)
        self.assertIn("RESULT: SUCCESS.", out)
        for line in result["lines"]:
            self.assertTrue(line.startswith(ALLOWED_PREFIXES), line)
        log_path = Path(result["logPath"])
        self.assertEqual(log_path.read_text(encoding="utf-8"), out + "\n")

    def test_supervision_only_needs_confirm_and_changes_nothing_without_it(self):
        backend = FakeBackend()
        result = self.run_step(backend=backend, confirm=False, supervise_only=True)
        self.assertFalse(result["ok"])
        self.assertEqual(result["status"], "action_needed")
        self.assertEqual(backend.calls, [])
        self.assertIn("Send supervision setting only (phone is in setup) again.", "\n".join(result["lines"]))

    def test_supervision_only_uses_the_same_refusals(self):
        for device, text in (
            ({"locked": True}, "REFUSED"),
            ({"product_version": "28.0"}, "REFUSED"),
            ({"product_version": "26.4"}, "REFUSED"),
        ):
            backend = FakeBackend(**device)
            result = self.run_step(backend=backend, supervise_only=True)
            out = "\n".join(result["lines"])
            self.assertFalse(result["ok"], out)
            self.assertIn(text, out)
            self.assertEqual(backend.sent_configs, [])
            self.assertEqual(backend.restores, [])

    def test_supervision_only_pairs_if_needed_and_requires_setup_connection(self):
        backend = FakeBackend(paired=False)
        result = self.run_step(backend=backend, supervise_only=True)
        out = "\n".join(result["lines"])
        self.assertTrue(result["ok"], out)
        self.assertEqual(backend.pair_calls, 1)
        self.assertEqual(backend.sent_configs[0]["ConfigurationURL"], URL)

        gone = FakeBackend()
        gone.info_error = DeviceError(ErrorCode.NOT_CONNECTED, "no device")
        result = self.run_step(backend=gone, supervise_only=True)
        self.assertFalse(result["ok"])
        self.assertEqual(gone.sent_configs, [])

    def test_supervision_only_already_supervised_changes_nothing(self):
        backend = FakeBackend()
        backend.cloud_config = {"IsSupervised": True}
        result = self.run_step(backend=backend, supervise_only=True)
        self.assertTrue(result["ok"])
        self.assertEqual(backend.sent_configs, [])

    def test_device_info_reads_setup_mode(self):
        from supv.device import DeviceInfo

        self.assertIs(DeviceInfo.from_helper({"setup_mode": True}).setup_mode, True)
        self.assertIs(DeviceInfo.from_helper({"setup_mode": False}).setup_mode, False)
        self.assertIsNone(DeviceInfo.from_helper({}).setup_mode)
        self.assertIsNone(DeviceInfo.from_helper({"setup_mode": "yes"}).setup_mode)

    def test_never_uses_the_system_restore_flag(self):
        from supv.device import RESTORE_FLAGS, build_restore_command

        self.assertNotIn("--system", RESTORE_FLAGS)
        command = build_restore_command(UDID, Path("/tmp/backup"))
        self.assertNotIn("--system", command)
        self.assertIn("--skip-apps", command)
        self.assertIn("--remove", command)
        self.assertIn("--reboot", command)
        self.assertNotIn("erase", " ".join(command).lower())


if __name__ == "__main__":
    unittest.main()
