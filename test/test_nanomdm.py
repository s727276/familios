"""Tests for the FamiliOS NanoMDM manager.

These tests do not run the real NanoMDM or SCEP programs. They use fake local
HTTP servers for the NanoMDM API and the two upstream services behind the
proxy, and openssl for a test certificate and key.
"""

import base64
import http.server
import json
import os
import plistlib
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import nanomdm  # noqa: E402

TOPIC = "com.apple.mgmt.External.e3b8ceac-1f18-2c8e-8a63-dd17d99435d9"
HAS_OPENSSL = shutil.which("openssl") is not None


class FakeProc:
    def __init__(self):
        self.terminated = False

    def poll(self):
        return None

    def terminate(self):
        self.terminated = True

    def wait(self, timeout=None):
        return 0

    def kill(self):
        pass


class FakeNanoMdm:
    """A fake NanoMDM API on 127.0.0.1."""

    def __init__(self, push_error=False, push_error_no_uuid=False):
        outer = self
        self.requests = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                return

            def do_PUT(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length) if length else b""
                outer.requests.append((self.path, dict(self.headers), body))
                code = 200
                if self.path == "/v1/pushcert":
                    payload = {"topic": TOPIC, "not_after": "2027-12-31T00:00:00Z"}
                elif self.path.startswith("/v1/enqueue/"):
                    if outer.push_error_no_uuid:
                        code = 500
                        payload = {"error": "push data missing for id"}
                    elif outer.push_error:
                        code = 500
                        payload = {"status": {self.path.rsplit("/", 1)[-1]: {"push_error": "push data missing for id"}},
                                   "command_uuid": "x", "request_type": "x"}
                    else:
                        payload = {"status": {self.path.rsplit("/", 1)[-1]: {"push_result": "push-id"}},
                                   "command_uuid": "x", "request_type": "x"}
                else:
                    self.send_response(404)
                    self.end_headers()
                    return
                data = json.dumps(payload).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.push_error = push_error
        self.push_error_no_uuid = push_error_no_uuid
        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)


class FakeUpstreams:
    """Fake SCEP and MDM services behind the proxy."""

    def __init__(self):
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                return

            def _reply(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length) if length else b""
                if self.server.name == "scep":
                    data = b"FAKE-CA-CERT"
                    content_type = "application/x-x509-ca-cert"
                else:
                    outer.mdm_requests.append((self.command, self.path, body))
                    data = json.dumps({
                        "method": self.command,
                        "path": self.path,
                        "body": body.decode("utf-8", errors="replace"),
                    }).encode("utf-8")
                    content_type = "application/json"
                self.send_response(200)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(data)

            do_GET = _reply
            do_POST = _reply
            do_PUT = _reply
            do_HEAD = _reply

        self.mdm_requests = []
        self.scep = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.scep.name = "scep"
        self.mdm = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.mdm.name = "mdm"
        self.threads = []
        for httpd in (self.scep, self.mdm):
            thread = threading.Thread(target=httpd.serve_forever, daemon=True)
            thread.start()
            self.threads.append(thread)

    def close(self):
        for httpd in (self.scep, self.mdm):
            httpd.shutdown()
            httpd.server_close()
        for thread in self.threads:
            thread.join(timeout=5)


class HelperTests(unittest.TestCase):
    def test_platform_tags_and_release_urls(self):
        self.assertEqual(nanomdm._platform_tag("Darwin", "arm64"), ("darwin", "arm64"))
        self.assertEqual(nanomdm._platform_tag("Darwin", "x86_64"), ("darwin", "amd64"))
        self.assertEqual(nanomdm._platform_tag("Linux", "aarch64"), ("linux", "arm64"))
        with self.assertRaises(nanomdm.NanoMdmError):
            nanomdm._platform_tag("Windows", "amd64")
        self.assertIn("nanomdm-darwin-arm64-v0.9.0.zip", nanomdm.nanomdm_zip_url("darwin", "arm64"))
        self.assertIn("scepserver-darwin-arm64-v2.3.0.zip", nanomdm.scep_zip_url("darwin", "arm64"))

    def test_tunnel_address_check(self):
        self.assertEqual(nanomdm.normalize_tunnel_url(" https://random.trycloudflare.com/x/y "),
                         "https://random.trycloudflare.com")
        for bad in ("", "http://random.trycloudflare.com", "ftp://x.example", "not a url",
                    "https://user:pass@x.example"):
            with self.assertRaises(nanomdm.NanoMdmError, msg=bad):
                nanomdm.normalize_tunnel_url(bad)

    def test_command_plists(self):
        info = plistlib.loads(nanomdm.cmd_device_information("CMD-INFO"))
        self.assertEqual(info["Command"]["RequestType"], "DeviceInformation")
        self.assertIn("DeviceName", info["Command"]["QueryResponses"])
        self.assertEqual(info["CommandUUID"], "CMD-INFO")

        listed = plistlib.loads(nanomdm.cmd_profile_list("CMD-LIST"))
        self.assertEqual(listed["Command"]["RequestType"], "ProfileList")

        profile = b"<plist><dict><key>PayloadType</key><string>Configuration</string></dict></plist>"
        install = plistlib.loads(nanomdm.cmd_install_profile(profile, "CMD-INSTALL"))
        self.assertEqual(install["Command"]["RequestType"], "InstallProfile")
        self.assertEqual(install["Command"]["Payload"], profile)
        with self.assertRaises(nanomdm.NanoMdmError):
            nanomdm.cmd_install_profile(b"")

    def test_install_from_paths_and_missing_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            nano = Path(tmp) / "nanomdm"
            scep = Path(tmp) / "scepserver"
            nano.write_text("#!/bin/sh\n")
            scep.write_text("#!/bin/sh\n")
            manager = nanomdm.NanoMdmManager(os.path.join(tmp, "data"))
            result = manager.install(nanomdm_path=str(nano), scepserver_path=str(scep))
            self.assertTrue(result["ok"])
            status = manager.status()
            self.assertTrue(status["installed"])
            self.assertTrue(os.access(manager.nanomdm_bin, os.X_OK))
            self.assertFalse(status["running"])

            other = nanomdm.NanoMdmManager(os.path.join(tmp, "data2"))
            with self.assertRaises(nanomdm.NanoMdmError) as ctx:
                other.install(nanomdm_path=os.path.join(tmp, "missing"), scepserver_path=str(scep))
            self.assertIn("not found", str(ctx.exception))
            with self.assertRaises(nanomdm.NanoMdmError) as ctx:
                other.start()
            self.assertIn("not installed", str(ctx.exception))

    def test_install_downloads_zip_and_extracts_the_program(self):
        import io
        import zipfile

        def make_zip(name):
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, "w") as archive:
                archive.writestr(f"folder/{name}", "#!/bin/sh\n")
                archive.writestr("folder/README.md", "read me")
            return buffer.getvalue()

        downloaded = []

        def fake_download(url):
            downloaded.append(url)
            return make_zip("nanomdm-darwin-arm64" if "nanomdm" in url.split("/")[-1] else "scepserver-darwin-arm64")

        with tempfile.TemporaryDirectory() as tmp:
            manager = nanomdm.NanoMdmManager(os.path.join(tmp, "data"), download_fn=fake_download,
                                             platform_override=("darwin", "arm64"))
            result = manager.install()
            self.assertTrue(result["ok"])
            self.assertTrue(manager.is_installed())
            self.assertEqual(len(downloaded), 2)
            self.assertTrue(downloaded[0].endswith("nanomdm-darwin-arm64-v0.9.0.zip"))
            self.assertTrue(downloaded[1].endswith("scepserver-darwin-arm64-v2.3.0.zip"))

    @unittest.skipUnless(HAS_OPENSSL, "openssl is needed for this test")
    def test_make_csr_creates_key_and_request(self):
        with tempfile.TemporaryDirectory() as tmp:
            manager = nanomdm.NanoMdmManager(os.path.join(tmp, "data"))
            result = manager.make_csr()
            self.assertTrue(result["ok"], result)
            self.assertTrue(manager.csr_path.is_file())
            self.assertTrue(manager.key_path.is_file())
            self.assertIn("BEGIN CERTIFICATE REQUEST", manager.read_csr())
            self.assertEqual(oct(manager.key_path.stat().st_mode & 0o777), "0o600")
            self.assertTrue(manager.status()["csrAvailable"])


@unittest.skipUnless(HAS_OPENSSL, "openssl is needed for this test")
class PushCertAndCommandTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cert = os.path.join(cls.tmp.name, "cert.pem")
        key = os.path.join(cls.tmp.name, "key.pem")
        subprocess.run(
            ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
             "-keyout", key, "-out", cert, "-days", "1", "-subj", "/CN=FamiliOS Test"],
            check=True, capture_output=True, timeout=60,
        )
        cls.cert_path = cert
        cls.key_path = key
        cls.cert_pem = Path(cert).read_text(encoding="utf-8")
        cls.key_pem = Path(key).read_text(encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        self.work = tempfile.TemporaryDirectory()
        self.fake = FakeNanoMdm()
        self.manager = nanomdm.NanoMdmManager(os.path.join(self.work.name, "data"))
        self.manager.nanomdm_port = self.fake.port
        self.manager._nm_proc = FakeProc()

    def tearDown(self):
        self.manager._nm_proc = None
        self.fake.close()
        self.work.cleanup()

    def test_normalize_pem_der_cert_and_key_text(self):
        pem = nanomdm.normalize_push_cert(self.cert_pem.encode("utf-8"))
        self.assertIn("-----BEGIN CERTIFICATE-----", pem)
        der = ssl.PEM_cert_to_DER_cert(self.cert_pem)
        self.assertIn("-----BEGIN CERTIFICATE-----", nanomdm.normalize_push_cert(der))
        with self.assertRaises(nanomdm.NanoMdmError):
            nanomdm.normalize_push_cert(b"not a certificate")
        key = nanomdm.normalize_private_key(self.key_pem.encode("utf-8"))
        self.assertIn("PRIVATE KEY", key)
        with self.assertRaises(nanomdm.NanoMdmError) as ctx:
            nanomdm.normalize_private_key(b"-----BEGIN ENCRYPTED PRIVATE KEY-----\nabc\n-----END ENCRYPTED PRIVATE KEY-----")
        self.assertIn("password", str(ctx.exception))
        with self.assertRaises(nanomdm.NanoMdmError):
            nanomdm.normalize_private_key(b"hello")

    def test_upload_push_cert_by_path_stores_the_topic(self):
        result = self.manager.upload_push_cert(cert_path=self.cert_path, key_path=self.key_path)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["topic"], TOPIC)
        self.assertEqual(result["notAfter"], "2027-12-31T00:00:00Z")
        self.assertEqual(self.manager.status()["topic"], TOPIC)
        path, headers, body = self.fake.requests[0]
        self.assertEqual(path, "/v1/pushcert")
        self.assertIn("Basic ", headers.get("Authorization", ""))
        auth = base64.b64decode(headers["Authorization"].split(" ", 1)[1]).decode("utf-8")
        self.assertTrue(auth.startswith("nanomdm:"))
        self.assertIn(b"-----BEGIN CERTIFICATE-----", body)
        self.assertIn(b"PRIVATE KEY-----", body)

    def test_local_placeholder_topic_is_saved_reused_and_replaced_by_a_real_certificate(self):
        status = self.manager.status()
        topic = status["topic"]
        self.assertRegex(
            topic,
            r"^com\.apple\.mgmt\.External\.[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",
        )
        self.assertTrue(status["topicLocal"])
        self.assertEqual(status["topicLabel"], "local topic with no Apple push")
        self.assertEqual(self.manager.status()["topic"], topic)
        events = [e["message"] for e in self.manager.state["events"]]
        self.assertTrue(any("local placeholder push topic" in m for m in events))

        reloaded = nanomdm.NanoMdmManager(os.path.join(self.work.name, "data"))
        self.assertEqual(reloaded.status()["topic"], topic)
        self.assertTrue(reloaded.status()["topicLocal"])
        self.assertEqual(reloaded.status()["topicLabel"], "local topic with no Apple push")

        result = self.manager.upload_push_cert(cert_path=self.cert_path, key_path=self.key_path)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["topic"], TOPIC)
        self.assertIn("replaced the local placeholder topic", result["message"])
        status = self.manager.status()
        self.assertEqual(status["topic"], TOPIC)
        self.assertFalse(status["topicLocal"])
        self.assertEqual(status["topicLabel"], "Apple push certificate")
        again = nanomdm.NanoMdmManager(os.path.join(self.work.name, "data"))
        self.assertEqual(again.status()["topic"], TOPIC)
        self.assertFalse(again.status()["topicLocal"])

    def test_commands_without_a_push_certificate_queue_and_wait_for_the_next_check_in(self):
        self.manager.status()
        self.assertTrue(self.manager.status()["topicLocal"])
        fake = FakeNanoMdm(push_error=True)
        try:
            self.manager.nanomdm_port = fake.port
            self.manager.handle_webhook({"topic": "mdm.Authenticate",
                                         "checkin_event": {"udid": "UDID-1", "ids": {"id": "ENROLL-1"}}})
            result = self.manager.device_command("ENROLL-1", "ProfileList")
            self.assertTrue(result["ok"], result)
            self.assertIn("no Apple push certificate", result["message"])
            self.assertIn("instant push is off", result["message"])
            self.assertIn("next check-in", result["message"])
            self.assertNotIn("could not send the Apple push notification", result["message"])
            self.assertEqual(len(self.manager.state["pendingCommands"]), 2)  # auto query + ProfileList
            events = [e["message"] for e in self.manager.state["events"]]
            self.assertTrue(any("no Apple push: instant push is off" in m for m in events))
            installed = self.manager.install_restrictions("ENROLL-1", b"<plist/>")
            self.assertTrue(installed["ok"])
            self.assertIn("waiting profile at the next check-in", installed["message"])
        finally:
            fake.close()

    def test_enqueue_with_a_push_error_and_no_command_uuid_still_queues_without_push(self):
        self.manager.status()
        fake = FakeNanoMdm(push_error_no_uuid=True)
        try:
            self.manager.nanomdm_port = fake.port
            self.manager.handle_webhook({"topic": "mdm.Authenticate",
                                         "checkin_event": {"udid": "UDID-1", "ids": {"id": "ENROLL-1"}}})
            result = self.manager.device_command("ENROLL-1", "ProfileList")
            self.assertTrue(result["ok"], result)
            self.assertIn("next check-in", result["message"])
            self.assertEqual(len(self.manager.state["pendingCommands"]), 2)

            # With a real certificate the same answer is a plain error.
            self.manager.state["topic"] = TOPIC
            self.manager.state["topicLocal"] = False
            self.manager._save_state_locked()
            with self.assertRaises(nanomdm.NanoMdmError) as ctx:
                self.manager.device_command("ENROLL-1", "ProfileList")
            self.assertIn("refused the command", str(ctx.exception))
        finally:
            fake.close()

    def test_upload_push_cert_by_text_and_plain_errors(self):
        result = self.manager.upload_push_cert(cert_text=self.cert_pem, key_text=self.key_pem)
        self.assertTrue(result["ok"], result)
        with self.assertRaises(nanomdm.NanoMdmError) as ctx:
            self.manager.upload_push_cert(cert_text="", key_text="", cert_path="/nope", key_path="/nope")
        self.assertIn("not found", str(ctx.exception))
        self.manager._nm_proc = None
        with self.assertRaises(nanomdm.NanoMdmError) as ctx:
            self.manager.upload_push_cert(cert_path=self.cert_path, key_path=self.key_path)
        self.assertIn("not running", str(ctx.exception))

    def test_webhook_enroll_query_and_install_profile_flow(self):
        self.manager.state["topic"] = TOPIC
        self.manager._save_state_locked()
        auth = {"topic": "mdm.Authenticate",
                "checkin_event": {"udid": "00008110-000000000000001E", "ids": {"id": "ENROLL-1", "type": "Device"}}}
        self.assertTrue(self.manager.handle_webhook(auth)["ok"])
        device = self.manager.status()["devices"][0]
        self.assertEqual(device["id"], "ENROLL-1")
        self.assertEqual(device["udid"], "00008110-000000000000001E")
        # The automatic DeviceInformation command was queued to NanoMDM.
        paths = [r[0] for r in self.fake.requests]
        self.assertIn("/v1/enqueue/ENROLL-1", paths)
        queued = plistlib.loads(self.fake.requests[0][2])
        self.assertEqual(queued["Command"]["RequestType"], "DeviceInformation")
        command_uuid = queued["CommandUUID"]

        response = plistlib.dumps({
            "CommandUUID": command_uuid,
            "QueryResponses": {"DeviceName": "Andrew's iPhone", "ModelName": "iPhone 15 Pro",
                               "OSVersion": "18.1", "SerialNumber": "F2LX1234"},
        }, fmt=plistlib.FMT_XML)
        self.manager.handle_webhook({
            "topic": "mdm.Connect",
            "acknowledge_event": {"udid": "00008110-000000000000001E", "ids": {"id": "ENROLL-1"},
                                  "status": "Acknowledged", "command_uuid": command_uuid,
                                  "raw_payload": base64.b64encode(response).decode("ascii")},
        })
        device = self.manager.status()["devices"][0]
        self.assertEqual(device["name"], "Andrew's iPhone")
        self.assertEqual(device["model"], "iPhone 15 Pro")
        self.assertEqual(device["osVersion"], "18.1")
        self.assertEqual(device["serialNumber"], "F2LX1234")
        self.assertEqual(device["lastCommand"], "DeviceInformation: Acknowledged")

        listed = self.manager.device_command("ENROLL-1", "ProfileList")
        self.assertTrue(listed["ok"])
        list_cmd = plistlib.loads(self.fake.requests[-1][2])
        self.assertEqual(list_cmd["Command"]["RequestType"], "ProfileList")
        list_uuid = list_cmd["CommandUUID"]
        profiles = plistlib.dumps({"CommandUUID": list_uuid, "ProfileList": [
            {"PayloadDisplayName": "School"}, {"PayloadDisplayName": "Wi-Fi"},
        ]}, fmt=plistlib.FMT_XML)
        self.manager.handle_webhook({
            "topic": "mdm.Connect",
            "acknowledge_event": {"ids": {"id": "ENROLL-1"}, "udid": "00008110-000000000000001E",
                                  "status": "Acknowledged", "command_uuid": list_uuid,
                                  "raw_payload": base64.b64encode(profiles).decode("ascii")},
        })
        self.assertEqual(self.manager.status()["devices"][0]["profileCount"], 2)

        profile_bytes = b"<plist><dict><key>PayloadType</key><string>Configuration</string></dict></plist>"
        installed = self.manager.install_restrictions("ENROLL-1", profile_bytes)
        self.assertTrue(installed["ok"])
        install_cmd = plistlib.loads(self.fake.requests[-1][2])
        self.assertEqual(install_cmd["Command"]["RequestType"], "InstallProfile")
        self.assertEqual(install_cmd["Command"]["Payload"], profile_bytes)

        with self.assertRaises(nanomdm.NanoMdmError) as ctx:
            self.manager.install_restrictions("ENROLL-1", None)
        self.assertIn("restrictions profile", str(ctx.exception))
        with self.assertRaises(nanomdm.NanoMdmError):
            self.manager.device_command("ENROLL-1", "EraseDevice")
        with self.assertRaises(nanomdm.NanoMdmError) as ctx:
            self.manager.device_command("NO-SUCH", "ProfileList")
        self.assertIn("not in the list", str(ctx.exception))

    def test_enqueue_with_push_error_is_still_queued_with_a_plain_warning(self):
        self.manager.state["topic"] = TOPIC
        self.manager.state["topicLocal"] = False
        self.manager.state["topicLabel"] = "Apple push certificate"
        self.manager._save_state_locked()
        fake = FakeNanoMdm(push_error=True)
        try:
            self.manager.nanomdm_port = fake.port
            self.manager.handle_webhook({"topic": "mdm.Authenticate",
                                         "checkin_event": {"udid": "UDID-1", "ids": {"id": "ENROLL-1"}}})
            result = self.manager.device_command("ENROLL-1", "ProfileList")
            self.assertTrue(result["ok"])
            self.assertIn("could not send the Apple push notification", result["message"])
            self.assertIn("push data missing for id", result["message"])
            self.assertIn("waits in NanoMDM", result["message"])
            self.assertEqual(len(self.manager.state["pendingCommands"]), 2)  # auto query + ProfileList
            events = [e["message"] for e in self.manager.state["events"]]
            self.assertTrue(any("Apple push failed: push data missing for id" in m for m in events))
            installed = self.manager.install_restrictions("ENROLL-1", b"<plist/>")
            self.assertTrue(installed["ok"])
            self.assertIn("profile waits in NanoMDM", installed["message"])
        finally:
            fake.close()

    def test_webhook_checkout_and_bad_input(self):
        self.manager.handle_webhook({"topic": "mdm.Authenticate",
                                     "checkin_event": {"udid": "UDID-1", "ids": {"id": "ENROLL-1"}}})
        self.manager.handle_webhook({"topic": "mdm.CheckOut",
                                     "checkin_event": {"udid": "UDID-1", "ids": {"id": "ENROLL-1"}}})
        self.assertTrue(self.manager.status()["devices"][0]["checkedOut"])
        self.assertFalse(self.manager.handle_webhook(["not", "a", "dict"])["ok"])
        self.assertTrue(self.manager.handle_webhook({"topic": "mdm.TokenUpdate"})["ok"])


class ProxyTests(unittest.TestCase):
    def setUp(self):
        self.upstreams = FakeUpstreams()
        self.work = tempfile.TemporaryDirectory()
        self.manager = nanomdm.NanoMdmManager(
            os.path.join(self.work.name, "data"), proxy_port=0,
            enrollment_getter=lambda: b"ENROLLMENT-PROFILE",
            restrictions_getter=lambda: None,
        )
        self.manager.scep_port = self.upstreams.scep.server_address[1]
        self.manager.nanomdm_port = self.upstreams.mdm.server_address[1]
        with self.manager.lock:
            self.manager._start_proxy_locked()
        self.base = f"http://127.0.0.1:{self.manager.proxy_port_value}"

    def tearDown(self):
        self.manager.stop()
        self.upstreams.close()
        self.work.cleanup()

    def request(self, path, data=None, method=None):
        request = urllib.request.Request(self.base + path, data=data, method=method)
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.status, dict(response.headers), response.read()
        except urllib.error.HTTPError as err:
            return err.code, dict(err.headers), err.read()

    def test_enrollment_profile_is_served_locally_through_the_proxy(self):
        status, headers, body = self.request("/enroll/enrollment.mobileconfig")
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Type"], "application/x-apple-aspen-config")
        self.assertEqual(body, b"ENROLLMENT-PROFILE")
        status, _, _ = self.request("/enroll/restrictions.mobileconfig")
        self.assertEqual(status, 404)

    def test_scep_and_mdm_are_forwarded_to_their_services(self):
        status, _, body = self.request("/scep?operation=GetCACert")
        self.assertEqual(status, 200)
        self.assertEqual(body, b"FAKE-CA-CERT")

        status, headers, body = self.request("/mdm", data=b"<plist/>", method="PUT")
        self.assertEqual(status, 200)
        echo = json.loads(body)
        self.assertEqual(echo["method"], "PUT")
        self.assertEqual(echo["path"], "/mdm")
        self.assertEqual(echo["body"], "<plist/>")

        status, _, body = self.request("/mdm?x=1", data=b"poll", method="PUT")
        self.assertEqual(json.loads(body)["path"], "/mdm?x=1")

    def test_api_and_other_paths_are_not_forwarded(self):
        before = len(self.upstreams.mdm_requests)
        for path in ("/v1/enqueue/ENROLL-1", "/v1/pushcert", "/", "/dbkv/x", "/mdm-other"):
            status, _, _ = self.request(path)
            self.assertEqual(status, 404, path)
        self.assertEqual(len(self.upstreams.mdm_requests), before)


if __name__ == "__main__":
    unittest.main()
