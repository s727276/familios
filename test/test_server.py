"""Tests for the FamiliOS helper server: static files, publish, enroll endpoints,
MDM check-in answers and the phone API error paths.

Run: python3 -m unittest discover -s test -p 'test_*.py'  (in the familios folder)
"""

import json
import os
import plistlib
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

ENROLLMENT_XML = '<?xml version="1.0" encoding="UTF-8"?>\n<plist version="1.0"><dict><key>Kind</key><string>enrollment</string></dict></plist>\n'
RESTRICTIONS_XML = '<?xml version="1.0" encoding="UTF-8"?>\n<plist version="1.0"><dict><key>Kind</key><string>restrictions</string></dict></plist>\n'


class ServerTests(unittest.TestCase):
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

    def request(self, path, data=None, method=None, content_type="application/json", headers=None):
        send_headers = dict(headers or {})
        if data is not None:
            if isinstance(data, (dict, list)):
                data = json.dumps(data).encode("utf-8")
            elif isinstance(data, str):
                data = data.encode("utf-8")
            send_headers["Content-Type"] = content_type
        req = urllib.request.Request(self.base + path, data=data, method=method, headers=send_headers)
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status, dict(resp.headers), resp.read()
        except urllib.error.HTTPError as err:
            return err.code, dict(err.headers), err.read()

    # ---------- static page ----------

    def test_index_page_is_served(self):
        status, headers, body = self.request("/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers["Content-Type"])
        text = body.decode("utf-8")
        self.assertIn("FamiliOS", text)
        self.assertIn("Wi-Fi mode", text)
        self.assertIn("NanoMDM mode", text)
        self.assertIn('type="radio"', text)
        self.assertIn('role="log"', text)
        # Third-party MDM provider links and the old anywhere mode are gone.
        for gone in ("Use anywhere mode", "ManageEngine", "Jamf Now", "Mosyle", "Miradore", "Add another MDM service"):
            self.assertNotIn(gone, text)
        self.assertIn("identity.apple.com/pushcert", text)
        self.assertIn("Supervise iPhone by USB", text)

    def test_js_and_css_are_served_and_other_files_are_not(self):
        status, headers, _ = self.request("/js/app.js")
        self.assertEqual(status, 200)
        self.assertIn("text/javascript", headers["Content-Type"])
        status, headers, _ = self.request("/css/style.css")
        self.assertEqual(status, 200)
        self.assertIn("text/css", headers["Content-Type"])
        for hidden in ("/server.py", "/phone.py", "/data/familios-enrollment.mobileconfig", "/js/../server.py", "/test/test_server.py"):
            status, _, _ = self.request(hidden)
            self.assertEqual(status, 404, hidden)

    def test_favicon_is_empty(self):
        status, _, body = self.request("/favicon.ico")
        self.assertEqual(status, 204)
        self.assertEqual(body, b"")

    # ---------- helper info ----------

    def test_info_uses_the_lan_address_for_the_enrollment_url(self):
        status, _, body = self.request("/api/info")
        self.assertEqual(status, 200)
        info = json.loads(body)
        self.assertTrue(info["ok"])
        self.assertEqual(info["port"], self.port)
        self.assertEqual(info["lanIp"], "192.168.1.50")
        self.assertEqual(info["lanBaseUrl"], f"http://192.168.1.50:{self.port}")
        self.assertEqual(info["enrollmentUrl"], f"http://192.168.1.50:{self.port}/enroll/enrollment.mobileconfig")
        self.assertEqual(info["restrictionsUrl"], f"http://192.168.1.50:{self.port}/enroll/restrictions.mobileconfig")
        self.assertEqual(info["serverUrl"], f"http://192.168.1.50:{self.port}/mdm/server")
        self.assertEqual(info["checkInUrl"], f"http://192.168.1.50:{self.port}/mdm/checkin")
        self.assertEqual(info["published"], {
            "enrollment": False, "restrictions": False, "cloudConfiguration": False,
            "enrollmentBytes": 0, "restrictionsBytes": 0, "cloudConfigurationBytes": 0,
        })
        self.assertEqual(info["checkins"], [])
        self.assertTrue(info["nanomdmAvailable"])

    def test_base_url_omits_port_80(self):
        self.assertEqual(server.base_url("192.168.1.50", 80), "http://192.168.1.50")
        self.assertEqual(server.base_url("192.168.1.50", 8787), "http://192.168.1.50:8787")

    def test_lan_ip_returns_a_string(self):
        ip = server.lan_ip()
        self.assertIsInstance(ip, str)
        self.assertTrue(len(ip) >= 7)

    # ---------- publish and enrollment files ----------

    def test_enroll_endpoints_are_404_before_publish(self):
        status, _, _ = self.request("/enroll/enrollment.mobileconfig")
        self.assertEqual(status, 404)
        status, _, _ = self.request("/enroll/restrictions.mobileconfig")
        self.assertEqual(status, 404)

    def test_publish_then_serve_enrollment_and_restrictions(self):
        status, _, body = self.request("/api/publish", {
            "enrollmentMobileconfig": ENROLLMENT_XML,
            "restrictionsMobileconfig": RESTRICTIONS_XML,
        })
        self.assertEqual(status, 200)
        result = json.loads(body)
        self.assertTrue(result["ok"])
        self.assertEqual(result["enrollmentUrl"], f"http://192.168.1.50:{self.port}/enroll/enrollment.mobileconfig")
        self.assertEqual(result["restrictionsUrl"], f"http://192.168.1.50:{self.port}/enroll/restrictions.mobileconfig")

        status, headers, body = self.request("/enroll/enrollment.mobileconfig")
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Type"], "application/x-apple-aspen-config")
        self.assertIn("familios-enrollment.mobileconfig", headers["Content-Disposition"])
        self.assertEqual(body.decode("utf-8"), ENROLLMENT_XML)

        status, headers, body = self.request("/enroll/restrictions.mobileconfig")
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Type"], "application/x-apple-aspen-config")
        self.assertEqual(body.decode("utf-8"), RESTRICTIONS_XML)

        # Files are kept in the data folder so a restart can serve them again.
        self.assertTrue((Path(self.tmp.name) / "familios-enrollment.mobileconfig").is_file())
        self.assertTrue((Path(self.tmp.name) / "familios-restrictions.mobileconfig").is_file())

        info = json.loads(self.request("/api/info")[2])
        self.assertTrue(info["published"]["enrollment"])
        self.assertTrue(info["published"]["restrictions"])
        self.assertEqual(info["published"]["enrollmentBytes"], len(ENROLLMENT_XML.encode("utf-8")))

    def test_publish_enrollment_only_leaves_restrictions_unpublished(self):
        status, _, _ = self.request("/api/publish", {"enrollmentMobileconfig": ENROLLMENT_XML})
        self.assertEqual(status, 200)
        status, _, _ = self.request("/enroll/enrollment.mobileconfig")
        self.assertEqual(status, 200)
        status, _, _ = self.request("/enroll/restrictions.mobileconfig")
        self.assertEqual(status, 404)

    def test_publish_rejects_bad_input(self):
        status, _, _ = self.request("/api/publish", b"{not json", method="POST")
        self.assertEqual(status, 400)
        status, _, _ = self.request("/api/publish", {"enrollmentMobileconfig": "   "})
        self.assertEqual(status, 400)
        status, _, _ = self.request("/api/publish", {})
        self.assertEqual(status, 400)
        status, _, _ = self.request("/api/publish", {"enrollmentMobileconfig": ["x"]})
        self.assertEqual(status, 400)
        status, _, _ = self.request("/api/publish", {"enrollmentMobileconfig": "x" * (server.MAX_BODY + 10)})
        self.assertEqual(status, 413)
        for path in ("/enroll/enrollment.mobileconfig", "/enroll/restrictions.mobileconfig"):
            self.assertEqual(self.request(path)[0], 404, path)

    # ---------- MDM check-in ----------

    def test_checkin_and_server_poll_answer_with_an_empty_plist(self):
        body = plistlib.dumps({"MessageType": "Authenticate", "UDID": "00008110-000000000000001E"}, fmt=plistlib.FMT_XML)
        status, headers, answer = self.request("/mdm/checkin", body, content_type="application/xml")
        self.assertEqual(status, 200)
        self.assertIn("application/xml", headers["Content-Type"])
        self.assertEqual(plistlib.loads(answer), {})

        poll = plistlib.dumps({"Status": "Idle", "UDID": "00008110-000000000000001E"}, fmt=plistlib.FMT_XML)
        status, _, answer = self.request("/mdm/server", poll, content_type="application/xml")
        self.assertEqual(status, 200)
        self.assertEqual(plistlib.loads(answer), {})

        info = json.loads(self.request("/api/info")[2])
        self.assertEqual(len(info["checkins"]), 2)
        self.assertEqual(info["checkins"][0]["source"], "check-in")
        self.assertIn("Authenticate", info["checkins"][0]["message"])
        self.assertEqual(info["checkins"][1]["source"], "command poll")
        self.assertIn("Idle", info["checkins"][1]["message"])

    def test_checkin_with_a_non_plist_body_is_still_answered(self):
        status, _, answer = self.request("/mdm/checkin", b"hello", content_type="text/plain")
        self.assertEqual(status, 200)
        self.assertEqual(plistlib.loads(answer), {})
        info = json.loads(self.request("/api/info")[2])
        self.assertIn("not a plist", info["checkins"][0]["message"])

    def test_get_on_mdm_endpoints_is_404(self):
        self.assertEqual(self.request("/mdm/checkin")[0], 404)
        self.assertEqual(self.request("/mdm/server")[0], 404)

    # ---------- phone API error paths (no phone in the test) ----------

    def test_phone_endpoints_report_missing_usbmuxd_plainly(self):
        status, _, body = self.request("/api/phone/devices")
        self.assertEqual(status, 200)
        result = json.loads(body)
        self.assertFalse(result["ok"])
        self.assertIn("usbmuxd is not running", result["message"])

        status, _, body = self.request("/api/phone/status")
        self.assertEqual(status, 200)
        self.assertFalse(json.loads(body)["ok"])

        status, _, body = self.request("/api/phone/profiles")
        self.assertEqual(status, 200)
        self.assertFalse(json.loads(body)["ok"])

        status, _, body = self.request("/api/phone/status?deviceId=abc")
        self.assertEqual(status, 400)

    def test_install_restrictions_needs_a_published_profile(self):
        status, _, body = self.request("/api/phone/install-restrictions", {})
        self.assertEqual(status, 409)
        result = json.loads(body)
        self.assertFalse(result["ok"])
        self.assertIn("Build files", result["message"])

        self.request("/api/publish", {"enrollmentMobileconfig": ENROLLMENT_XML, "restrictionsMobileconfig": RESTRICTIONS_XML})
        status, _, body = self.request("/api/phone/install-restrictions", {})
        self.assertEqual(status, 200)
        result = json.loads(body)
        self.assertFalse(result["ok"])
        self.assertIn("usbmuxd is not running", result["message"])

        status, _, _ = self.request("/api/phone/install-restrictions", {"deviceId": "seven"})
        self.assertEqual(status, 400)

    def test_unknown_api_routes_are_404_json(self):
        status, _, body = self.request("/api/nope")
        self.assertEqual(status, 404)
        self.assertEqual(json.loads(body)["ok"], False)
        status, _, _ = self.request("/api/nope", {})
        self.assertEqual(status, 404)

    # ---------- NanoMDM mode ----------

    def test_nanomdm_status_before_install(self):
        status, _, body = self.request("/api/nanomdm/status")
        self.assertEqual(status, 200)
        info = json.loads(body)
        self.assertTrue(info["ok"])
        self.assertFalse(info["installed"])
        self.assertFalse(info["running"])
        self.assertEqual(info["devices"], [])
        self.assertEqual(info["proxyTarget"], "http://127.0.0.1:19100")
        self.assertTrue(info["scepChallenge"])
        self.assertRegex(
            info["topic"],
            r"^com\.apple\.mgmt\.External\.[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",
        )
        self.assertTrue(info["topicLocal"])
        self.assertEqual(info["topicLabel"], "local topic with no Apple push")

    def test_nanomdm_actions_are_plain_errors_when_not_installed(self):
        status, _, body = self.request("/api/nanomdm/start", {})
        self.assertEqual(status, 200)
        result = json.loads(body)
        self.assertFalse(result["ok"])
        self.assertIn("not installed", result["message"])

        status, _, body = self.request("/api/nanomdm/push/upload", {
            "certPem": "-----BEGIN CERTIFICATE-----\nZmFrZQ==\n-----END CERTIFICATE-----",
            "keyPem": "-----BEGIN PRIVATE KEY-----\nZmFrZQ==\n-----END PRIVATE KEY-----",
        })
        self.assertFalse(json.loads(body)["ok"])
        self.assertIn("NanoMDM is not running", json.loads(body)["message"])

        status, _, body = self.request("/api/nanomdm/push/upload", {"certPath": "/no/such/cert.pem", "keyPath": "/no/such/key.pem"})
        self.assertFalse(json.loads(body)["ok"])
        self.assertIn("not found", json.loads(body)["message"])

        status, _, body = self.request("/api/nanomdm/devices/abc/command", {"requestType": "ProfileList"})
        self.assertFalse(json.loads(body)["ok"])
        self.assertIn("not in the list", json.loads(body)["message"])

    def test_nanomdm_tunnel_validation(self):
        status, _, body = self.request("/api/nanomdm/tunnel", {"tunnelUrl": "http://plain.example", "check": False})
        self.assertEqual(status, 200)
        result = json.loads(body)
        self.assertFalse(result["ok"])
        self.assertIn("https", result["message"])

        status, _, body = self.request("/api/nanomdm/tunnel", {"tunnelUrl": "https://random.trycloudflare.com/some/path", "check": False})
        result = json.loads(body)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["tunnelUrl"], "https://random.trycloudflare.com")
        info = json.loads(self.request("/api/nanomdm/status")[2])
        self.assertEqual(info["tunnelUrl"], "https://random.trycloudflare.com")
        self.assertEqual(info["enrollmentUrl"], "https://random.trycloudflare.com/enroll/enrollment.mobileconfig")
        self.assertEqual(info["serverUrl"], "https://random.trycloudflare.com/mdm")

        # Checking a tunnel without NanoMDM running gives a plain error, not a crash.
        status, _, body = self.request("/api/nanomdm/tunnel", {"tunnelUrl": "https://random.trycloudflare.com"})
        result = json.loads(body)
        self.assertTrue(result["ok"])
        self.assertFalse(result["checkOk"])
        self.assertIn("not running", result["checkError"])

    def test_nanomdm_webhook_records_the_phone_and_command_results(self):
        auth = {
            "topic": "mdm.Authenticate",
            "checkin_event": {"udid": "00008110-000000000000001E", "ids": {"id": "ENROLL-1", "type": "Device"}},
        }
        status, _, body = self.request("/nanomdm/webhook", auth)
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(body)["ok"])
        info = json.loads(self.request("/api/nanomdm/status")[2])
        self.assertEqual(len(info["devices"]), 1)
        device = info["devices"][0]
        self.assertEqual(device["id"], "ENROLL-1")
        self.assertEqual(device["udid"], "00008110-000000000000001E")
        self.assertEqual(device["lastEvent"], "mdm.Authenticate")

        # Simulate the result of the automatic DeviceInformation command.
        import base64
        result_plist = plistlib.dumps({
            "CommandUUID": "CMD-1",
            "QueryResponses": {"DeviceName": "Andrew's iPhone", "ModelName": "iPhone 15 Pro", "OSVersion": "18.1"},
        }, fmt=plistlib.FMT_XML)
        server_state = self.httpd.state
        manager = server_state.nanomdm
        with manager.lock:
            manager.state["pendingCommands"]["CMD-1"] = {"requestType": "DeviceInformation", "deviceId": "ENROLL-1"}
            manager._save_state_locked()
        connect = {
            "topic": "mdm.Connect",
            "acknowledge_event": {
                "udid": "00008110-000000000000001E",
                "ids": {"id": "ENROLL-1", "type": "Device"},
                "status": "Acknowledged",
                "command_uuid": "CMD-1",
                "raw_payload": base64.b64encode(result_plist).decode("ascii"),
            },
        }
        status, _, body = self.request("/nanomdm/webhook", connect)
        self.assertEqual(status, 200)
        info = json.loads(self.request("/api/nanomdm/status")[2])
        device = info["devices"][0]
        self.assertEqual(device["name"], "Andrew's iPhone")
        self.assertEqual(device["model"], "iPhone 15 Pro")
        self.assertEqual(device["osVersion"], "18.1")
        self.assertEqual(device["lastCommand"], "DeviceInformation: Acknowledged")

        status, _, body = self.request("/nanomdm/webhook", {"topic": "mdm.CheckOut", "checkin_event": {"udid": "00008110-000000000000001E", "ids": {"id": "ENROLL-1"}}})
        info = json.loads(self.request("/api/nanomdm/status")[2])
        self.assertTrue(info["devices"][0]["checkedOut"])

        status, _, body = self.request("/nanomdm/webhook", b"[1, 2]", method="POST")
        self.assertEqual(status, 400)

    def test_publish_cloud_configuration_and_supervise_error_paths(self):
        cloud_xml = plistlib.dumps({
            "IsSupervised": True,
            "ConfigurationURL": "https://random.trycloudflare.com/enroll/enrollment.mobileconfig",
        }, fmt=plistlib.FMT_XML).decode("utf-8")

        status, _, body = self.request("/api/phone/set-cloud-config", {})
        self.assertEqual(status, 409)
        self.assertIn("CloudConfigurationDetails", json.loads(body)["message"])

        status, _, body = self.request("/api/publish", {"cloudConfigurationPlist": cloud_xml})
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(body)["ok"])
        self.assertTrue((Path(self.tmp.name) / "CloudConfigurationDetails.plist").is_file())
        info = json.loads(self.request("/api/info")[2])
        self.assertTrue(info["published"]["cloudConfiguration"])
        self.assertEqual(info["published"]["cloudConfigurationBytes"], len(cloud_xml.encode("utf-8")))

        status, _, body = self.request("/api/phone/set-cloud-config", {})
        self.assertEqual(status, 200)
        result = json.loads(body)
        self.assertFalse(result["ok"])
        self.assertIn("usbmuxd is not running", result["message"])

        status, _, body = self.request("/api/phone/set-cloud-config", {"deviceId": "seven"})
        self.assertEqual(status, 400)

        status, _, _ = self.request("/api/publish", {"cloudConfigurationPlist": ["x"]})
        self.assertEqual(status, 400)

    def test_install_profile_through_nanomdm_needs_a_restrictions_profile_and_a_device(self):
        status, _, body = self.request("/api/nanomdm/devices/ENROLL-1/install-profile", {})
        self.assertEqual(status, 409)
        self.assertIn("restrictions profile", json.loads(body)["message"])
        self.request("/api/publish", {"restrictionsMobileconfig": RESTRICTIONS_XML})
        status, _, body = self.request("/api/nanomdm/devices/ENROLL-1/install-profile", {})
        self.assertEqual(status, 200)
        result = json.loads(body)
        self.assertFalse(result["ok"])
        self.assertIn("not in the list", result["message"])


REMOTE_HEADERS = {
    "Host": "familios-demo.trycloudflare.com",
    "X-Forwarded-For": "203.0.113.10",
    "X-Forwarded-Proto": "https",
    "Cf-Connecting-Ip": "203.0.113.10",
}


class RemoteAccessTests(unittest.TestCase):
    """PIN gate and remote limits for requests that come through a tunnel."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.original_socket = phone.USBMUXD_SOCKET
        phone.USBMUXD_SOCKET = os.path.join(self.tmp.name, "no-usbmuxd-here")
        self.httpd = server.create_server(
            "127.0.0.1", 0, data_dir=self.tmp.name, lan_ip_value="192.168.1.50",
            auth_options={"iterations": 1000},
        )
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

    def request(self, path, data=None, method=None, content_type="application/json", headers=None, remote=True):
        send_headers = dict(REMOTE_HEADERS) if remote else {}
        send_headers.update(headers or {})
        if data is not None:
            if isinstance(data, (dict, list)):
                data = json.dumps(data).encode("utf-8")
            elif isinstance(data, str):
                data = data.encode("utf-8")
            send_headers["Content-Type"] = content_type
        req = urllib.request.Request(self.base + path, data=data, method=method, headers=send_headers)
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status, dict(resp.headers), resp.read()
        except urllib.error.HTTPError as err:
            return err.code, dict(err.headers), err.read()

    def set_pin(self, pin="482915", current=None):
        body = {"newPin": pin}
        if current is not None:
            body["currentPin"] = current
        status, _, answer = self.request("/api/auth/pin", body, remote=False)
        self.assertEqual(status, 200)
        return json.loads(answer)

    def login(self, pin="482915", ip="203.0.113.10"):
        status, headers, body = self.request(
            "/api/session", {"pin": pin}, headers={"Cf-Connecting-Ip": ip},
        )
        cookie = None
        raw_cookie = headers.get("Set-Cookie")
        if raw_cookie:
            cookie = raw_cookie.split(";", 1)[0]
        return status, headers, json.loads(body), cookie

    # ---------- what a remote request sees before the PIN ----------

    def test_local_dashboard_needs_no_pin_and_remote_gets_the_login_page(self):
        status, _, body = self.request("/", remote=False)
        self.assertEqual(status, 200)
        self.assertIn("Build files", body.decode("utf-8"))

        status, _, body = self.request("/api/session", remote=False)
        session = json.loads(body)
        self.assertEqual(session, {"ok": True, "remote": False, "authenticated": True, "pinConfigured": False})

        for path in ("/", "/login", "/index.html"):
            status, headers, body = self.request(path)
            self.assertEqual(status, 200, path)
            self.assertIn("text/html", headers["Content-Type"])
            text = body.decode("utf-8")
            self.assertIn("Enter your PIN", text)
            self.assertNotIn("Build files", text)
            self.assertNotIn("SkipSetup", text)

        status, _, body = self.request("/api/session")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {"ok": True, "remote": True, "authenticated": False, "pinConfigured": False})

    def test_remote_api_and_script_need_the_pin_but_css_is_allowed(self):
        for path in ("/api/info", "/api/nanomdm/status", "/api/auth", "/api/phone/devices", "/api/session/unknown"):
            status, _, body = self.request(path)
            self.assertEqual(status, 401, path)
            self.assertEqual(json.loads(body), {"ok": False, "needsPin": True, "message": server.REMOTE_NEEDS_PIN_MESSAGE})

        status, _, body = self.request("/js/app.js")
        self.assertEqual(status, 401)
        self.assertNotIn("buildAllFiles", body.decode("utf-8"))

        status, headers, _ = self.request("/css/style.css")
        self.assertEqual(status, 200)
        self.assertIn("text/css", headers["Content-Type"])

        status, _, body = self.request("/favicon.ico")
        self.assertEqual(status, 204)
        self.assertEqual(body, b"")

    def test_remote_login_is_refused_until_a_pin_is_set(self):
        status, headers, body = self.request("/api/session", {"pin": "123456"})
        self.assertEqual(status, 403)
        self.assertIn("Set a PIN in Settings on the Mac first", body.decode("utf-8"))
        self.assertIsNone(headers.get("Set-Cookie"))

    def test_remote_posts_are_refused_before_the_pin(self):
        for path in ("/api/nanomdm/install", "/api/publish", "/api/auth/pin", "/nanomdm/webhook", "/enroll/enrollment.mobileconfig"):
            status, _, body = self.request(path, {"x": 1})
            self.assertEqual(status, 401, path)
            self.assertTrue(json.loads(body)["needsPin"], path)

    # ---------- PIN setup on the Mac ----------

    def test_local_pin_setup_stores_only_a_hash(self):
        status, _, body = self.request("/api/auth", remote=False)
        self.assertEqual(json.loads(body), {"ok": True, "pinConfigured": False})

        status, _, body = self.request("/api/auth/pin", {"newPin": "12345"}, remote=False)
        result = json.loads(body)
        self.assertFalse(result["ok"])
        self.assertIn("6 to 12 digits", result["message"])
        self.assertFalse((Path(self.tmp.name) / "auth.json").exists())

        result = self.set_pin("482915")
        self.assertTrue(result["ok"])
        self.assertNotIn("482915", json.dumps(result))
        raw = (Path(self.tmp.name) / "auth.json").read_text(encoding="utf-8")
        self.assertNotIn("482915", raw)
        self.assertIn("pbkdf2_sha256", raw)

        status, _, body = self.request("/api/auth", remote=False)
        self.assertEqual(json.loads(body), {"ok": True, "pinConfigured": True})

        # Changing needs the current PIN; a wrong one changes nothing.
        status, _, body = self.request("/api/auth/pin", {"newPin": "135790", "currentPin": "000000"}, remote=False)
        self.assertFalse(json.loads(body)["ok"])
        status, _, body = self.request("/api/auth/pin", {"newPin": "135790"}, remote=False)
        self.assertIn("current PIN", json.loads(body)["message"])
        status, _, body = self.request("/api/auth/remove", {"currentPin": "000000"}, remote=False)
        self.assertIn("current PIN", json.loads(body)["message"])
        status, _, body = self.request("/api/auth", remote=False)
        self.assertTrue(json.loads(body)["pinConfigured"])

    # ---------- login, rate limit, session ----------

    def test_wrong_pin_is_rate_limited(self):
        self.set_pin("482915")
        for attempt in range(4):
            status, headers, data, cookie = self.login("000000")
            self.assertEqual(status, 401, attempt)
            self.assertEqual(data["message"], "That PIN is not correct.")
            self.assertIsNone(cookie)
        status, _, data, cookie = self.login("000000")
        self.assertEqual(status, 401)
        self.assertIn("Too many wrong PINs", data["message"])
        self.assertIn("Wait", data["message"])
        self.assertIsNone(cookie)

        # The next attempt, even with the right PIN, must wait.
        status, headers, data, cookie = self.login("482915")
        self.assertEqual(status, 429)
        self.assertGreater(data["retryAfter"], 0)
        self.assertIn("Wait", data["message"])
        self.assertIsNone(headers.get("Set-Cookie"))

        # Another client (different tunnel IP) is not locked out.
        status, _, data, cookie = self.login("482915", ip="203.0.113.20")
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertTrue(cookie)

    def test_correct_pin_opens_a_remote_session_with_a_safe_cookie(self):
        self.set_pin("482915")
        status, headers, data, cookie = self.login("482915")
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        raw_cookie = headers["Set-Cookie"]
        self.assertTrue(cookie.startswith("familios_session="))
        for part in ("HttpOnly", "SameSite=Lax", "Secure", "Max-Age=43200", "Path=/"):
            self.assertIn(part, raw_cookie)
        self.assertNotIn("482915", raw_cookie)
        self.assertNotIn("482915", json.dumps(data))

        status, _, body = self.request("/", headers={"Cookie": cookie})
        self.assertEqual(status, 200)
        self.assertIn("FamiliOS", body.decode("utf-8"))

        status, _, body = self.request("/api/session", headers={"Cookie": cookie})
        self.assertEqual(json.loads(body), {"ok": True, "remote": True, "authenticated": True, "pinConfigured": True})

        # A made-up session token is refused.
        status, _, _ = self.request("/api/info", headers={"Cookie": "familios_session=made-up-token"})
        self.assertEqual(status, 401)

    def test_remote_session_is_stripped_and_local_controls_are_blocked(self):
        self.set_pin("482915")
        _, _, _, cookie = self.login("482915")
        auth_headers = {"Cookie": cookie}

        status, _, body = self.request("/api/info", headers=auth_headers)
        self.assertEqual(status, 200)
        info = json.loads(body)
        self.assertTrue(info["ok"])
        self.assertTrue(info["remote"])
        self.assertEqual(set(info["published"]), {"enrollment", "restrictions", "cloudConfiguration"})
        for private in ("lanIp", "localUrl", "lanBaseUrl", "enrollmentUrl", "restrictionsUrl", "serverUrl", "checkInUrl", "checkins", "port"):
            self.assertNotIn(private, info, private)

        status, _, body = self.request("/api/nanomdm/status", headers=auth_headers)
        self.assertEqual(status, 200)
        status_view = json.loads(body)
        self.assertTrue(status_view["ok"])
        self.assertTrue(status_view["running"] is False)
        self.assertEqual(status_view["proxyTarget"], "http://127.0.0.1:19100")
        self.assertEqual(status_view["devices"], [])
        self.assertFalse(status_view["restrictionsReady"])
        for secret in ("scepChallenge", "csrPath", "keyPath", "depotPath", "dataDir", "apiKey", "logs", "events", "statePath", "nanomdmUrl", "scepserverUrl", "proxyTarget"):
            if secret == "proxyTarget":
                continue
            self.assertNotIn(secret, status_view, secret)

        # Local-only reads and every other control say plainly they work only on the Mac.
        blocked_gets = (
            "/api/auth", "/api/phone/devices", "/api/phone/status", "/api/nanomdm/push/csr",
            "/api/nanomdm/unknown", "/api/session/unknown",
        )
        for path in blocked_gets:
            status, _, body = self.request(path, headers=auth_headers)
            self.assertEqual(status, 403, path)
            self.assertEqual(json.loads(body), {"ok": False, "message": server.REMOTE_BLOCK_MESSAGE})

        blocked_posts = (
            "/api/nanomdm/install", "/api/nanomdm/start", "/api/nanomdm/stop",
            "/api/nanomdm/push/make-csr", "/api/nanomdm/push/upload", "/api/nanomdm/tunnel",
            "/api/publish", "/api/auth/pin", "/api/auth/remove",
            "/api/phone/set-cloud-config", "/api/phone/status", "/api/phone/profiles",
            "/api/phone/install-restrictions", "/nanomdm/webhook", "/api/session/unknown",
        )
        for path in blocked_posts:
            status, _, body = self.request(path, {}, headers=auth_headers)
            self.assertEqual(status, 403, path)
            self.assertEqual(json.loads(body), {"ok": False, "message": server.REMOTE_BLOCK_MESSAGE})

        # The enrollment files and the MDM endpoints are not shared through the dashboard tunnel either.
        for path in ("/enroll/enrollment.mobileconfig", "/enroll/restrictions.mobileconfig", "/mdm/checkin", "/mdm/server", "/nanomdm/webhook"):
            status, _, _ = self.request(path, headers=auth_headers)
            self.assertEqual(status, 403, path)

    def test_remote_phone_actions_need_the_page_header(self):
        self.set_pin("482915")
        _, _, _, cookie = self.login("482915")
        auth_headers = {"Cookie": cookie}
        status, _, body = self.request("/api/publish", {"restrictionsMobileconfig": RESTRICTIONS_XML}, remote=False)
        self.assertEqual(status, 200)

        for path, payload in (
            ("/api/nanomdm/devices/ENROLL-1/command", {"requestType": "ProfileList"}),
            ("/api/nanomdm/devices/ENROLL-1/install-profile", {}),
        ):
            status, _, body = self.request(path, payload, headers=auth_headers)
            self.assertEqual(status, 403, path)
            self.assertIn("not from the FamiliOS page", json.loads(body)["message"])

            status, _, body = self.request(
                path, payload, headers={**auth_headers, "X-FamiliOS-Client": "dashboard"},
            )
            self.assertEqual(status, 200, path)
            result = json.loads(body)
            self.assertFalse(result["ok"])
            self.assertIn("not in the list", result["message"])

        # Other action names under a device are still local-only.
        status, _, _ = self.request(
            "/api/nanomdm/devices/ENROLL-1/erase", {},
            headers={**auth_headers, "X-FamiliOS-Client": "dashboard"},
        )
        self.assertEqual(status, 403)

    def test_logout_and_pin_changes_end_remote_sessions(self):
        self.set_pin("482915")
        _, _, _, cookie = self.login("482915")
        status, headers, body = self.request("/api/session/logout", {}, headers={"Cookie": cookie})
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(body)["ok"])
        self.assertIn("Max-Age=0", headers["Set-Cookie"])
        status, _, _ = self.request("/api/info", headers={"Cookie": cookie})
        self.assertEqual(status, 401)

        _, _, _, cookie = self.login("482915", ip="203.0.113.11")
        status, _, _ = self.request("/api/info", headers={"Cookie": cookie})
        self.assertEqual(status, 200)
        result = self.set_pin("135790", current="482915")
        self.assertTrue(result["ok"])
        status, _, _ = self.request("/api/info", headers={"Cookie": cookie})
        self.assertEqual(status, 401)
        status, _, _, old_cookie = self.login("482915", ip="203.0.113.12")
        self.assertEqual(status, 401)
        self.assertIsNone(old_cookie)
        status, _, _, cookie = self.login("135790", ip="203.0.113.12")
        self.assertEqual(status, 200)
        self.assertTrue(cookie)

        status, _, body = self.request("/api/auth/remove", {"currentPin": "135790"}, remote=False)
        self.assertTrue(json.loads(body)["ok"])
        status, _, _ = self.request("/api/info", headers={"Cookie": cookie})
        self.assertEqual(status, 401)
        status, _, body, _ = self.login("135790", ip="203.0.113.13")
        self.assertEqual(status, 403)
        self.assertIn("Set a PIN in Settings on the Mac first", body["message"])

        # Once the session is gone even the login page is shown again.
        status, _, body = self.request("/", headers={"Cookie": cookie})
        self.assertEqual(status, 200)
        self.assertIn("Enter your PIN", body.decode("utf-8"))

    def test_local_controls_still_work_when_a_pin_is_set(self):
        self.set_pin("482915")
        status, _, body = self.request("/api/info", remote=False)
        info = json.loads(body)
        self.assertEqual(info["lanIp"], "192.168.1.50")
        self.assertNotIn("remote", info)
        status, _, body = self.request("/api/nanomdm/status", remote=False)
        self.assertTrue(json.loads(body)["scepChallenge"])
        status, _, _ = self.request("/api/auth/pin", {"newPin": "135790", "currentPin": "482915"}, remote=False)
        self.assertEqual(status, 200)
        status, _, body = self.request("/api/session", {"pin": "anything"}, remote=False)
        self.assertTrue(json.loads(body)["ok"])
        self.assertFalse(json.loads(body)["remote"])

    def test_tunnel_headers_and_other_host_names_count_as_remote(self):
        local = ("127.0.0.1", 50000)
        self.assertFalse(server.is_remote_request({"Host": f"localhost:{self.port}"}, local))
        self.assertFalse(server.is_remote_request({"Host": f"127.0.0.1:{self.port}"}, local))
        self.assertFalse(server.is_remote_request({"Host": f"[::1]:{self.port}"}, ("::1", 50000)))

        # The tunnel connects from 127.0.0.1, so the headers and Host must decide.
        self.assertTrue(server.is_remote_request({"Host": "localhost:8787", "X-Forwarded-For": "1.2.3.4"}, local))
        self.assertTrue(server.is_remote_request({"Host": "localhost:8787", "Forwarded": "for=1.2.3.4"}, local))
        self.assertTrue(server.is_remote_request({"Host": "localhost:8787", "Cf-Connecting-Ip": "1.2.3.4"}, local))
        self.assertTrue(server.is_remote_request({"Host": "localhost:8787", "Cf-Ray": "abc"}, local))
        self.assertTrue(server.is_remote_request({"Host": "localhost:8787", "Tailscale-User-Login": "a@b"}, local))
        self.assertTrue(server.is_remote_request({"Host": "localhost:8787", "X-Forwarded-Proto": "https"}, local))
        self.assertTrue(server.is_remote_request({"Host": "localhost:8787", "Via": "1.1 proxy"}, local))
        self.assertTrue(server.is_remote_request({"Host": "abc.trycloudflare.com"}, local))
        self.assertTrue(server.is_remote_request({"Host": "192.168.1.20:8787"}, local))
        self.assertTrue(server.is_remote_request({}, local))
        self.assertTrue(server.is_remote_request({"Host": "localhost:8787"}, ("192.168.1.20", 50000)))

        # A remote request with a strange Host still cannot reach local-only data.
        status, _, body = self.request("/api/info", headers={"X-Forwarded-For": "198.51.100.7", "Host": "localhost:8787"})
        self.assertEqual(status, 401)
        self.assertTrue(json.loads(body)["needsPin"])


if __name__ == "__main__":
    unittest.main()
