"""Mock tests for the FamiliOS helper USB supervision endpoint."""

import json
import plistlib
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import phone  # noqa: E402
import server  # noqa: E402


class UsbSuperviseEndpointTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.original_socket = phone.USBMUXD_SOCKET
        phone.USBMUXD_SOCKET = os.path.join(self.tmp.name, "no-usbmuxd-here")
        self.httpd = server.create_server("127.0.0.1", 0, data_dir=self.tmp.name, lan_ip_value="192.168.1.50")
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.port}"

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)
        phone.USBMUXD_SOCKET = self.original_socket
        self.tmp.cleanup()

    def request(self, path, data=None, headers=None):
        send_headers = dict(headers or {})
        if data is not None:
            data = json.dumps(data).encode("utf-8")
            send_headers["Content-Type"] = "application/json"
        req = urllib.request.Request(self.base + path, data=data, method="POST" if data is not None else None, headers=send_headers)
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as err:
            return err.code, err.read()

    def test_page_describes_one_usb_step_and_prepares_confirm_box(self):
        status, body = self.request("/")
        self.assertEqual(status, 200)
        text = body.decode("utf-8")
        self.assertIn("Supervise iPhone by USB", text)
        self.assertIn("one USB step", text)
        self.assertIn("nanomdm-supervise-confirm", text)
        self.assertIn("I turned off Find My and made a full backup", text)
        self.assertIn("No separate supervisor tool is needed", text)
        self.assertIn("nanomdm-supervise-only", text)
        self.assertIn("Send supervision setting only (phone is in setup)", text)
        self.assertIn("idevicebackup2", text)

    def test_endpoint_needs_a_built_plist_then_passes_current_bytes_and_confirm(self):
        status, body = self.request("/api/phone/supervise", {"confirm": False})
        self.assertEqual(status, 409)
        self.assertIn("CloudConfigurationDetails", json.loads(body)["message"])

        cloud_xml = plistlib.dumps({
            "IsSupervised": True,
            "ConfigurationURL": "https://random.trycloudflare.com/enroll/enrollment.mobileconfig",
        }, fmt=plistlib.FMT_XML).decode("utf-8")
        status, _ = self.request("/api/publish", {"cloudConfigurationPlist": cloud_xml})
        self.assertEqual(status, 200)

        calls = []

        def fake_run(cloud, *, confirm=False, supervise_only=False):
            calls.append((cloud, confirm, supervise_only))
            lines = [
                "STEP 1: Safety check before any change.",
                "RESULT: SUCCESS. Supervision is ON." if confirm else "RESULT: ACTION NEEDED. Confirm first.",
            ]
            return {
                "ok": confirm,
                "status": "success" if confirm else "action_needed",
                "lines": lines,
                "logPath": "/tmp/supervisor-test.log",
                "message": lines[-1],
            }

        original = server.usb_supervisor.run
        server.usb_supervisor.run = fake_run
        try:
            status, body = self.request("/api/phone/supervise", {"confirm": False})
            self.assertEqual(status, 200)
            result = json.loads(body)
            self.assertFalse(result["ok"])
            self.assertEqual(result["status"], "action_needed")
            self.assertEqual(result["lines"][0], "STEP 1: Safety check before any change.")

            status, body = self.request("/api/phone/supervise", {"confirm": True})
            self.assertEqual(status, 200)
            result = json.loads(body)
            self.assertTrue(result["ok"])
            self.assertEqual(result["status"], "success")
            self.assertEqual(result["logPath"], "/tmp/supervisor-test.log")

            status, body = self.request("/api/phone/supervise", {"confirm": True, "superviseOnly": True})
            self.assertEqual(status, 200)
            result = json.loads(body)
            self.assertTrue(result["ok"])
        finally:
            server.usb_supervisor.run = original

        self.assertEqual(len(calls), 3)
        self.assertIs(calls[0][1], False)
        self.assertIs(calls[1][1], True)
        self.assertFalse(calls[1][2])
        self.assertIs(calls[2][1], True)
        self.assertIs(calls[2][2], True)
        self.assertEqual(calls[0][0], cloud_xml.encode("utf-8"))
        self.assertEqual(calls[1][0], cloud_xml.encode("utf-8"))
        self.assertEqual(calls[2][0], cloud_xml.encode("utf-8"))

    def test_remote_request_is_blocked_before_the_pin(self):
        status, body = self.request(
            "/api/phone/supervise", {"confirm": True},
            headers={
                "Host": "familios-demo.trycloudflare.com",
                "X-Forwarded-For": "203.0.113.10",
                "X-Forwarded-Proto": "https",
                "Cf-Connecting-Ip": "203.0.113.10",
            },
        )
        self.assertEqual(status, 401)
        self.assertTrue(json.loads(body)["needsPin"])


if __name__ == "__main__":
    unittest.main()
