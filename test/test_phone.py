"""Tests for the FamiliOS phone bridge.

These use a fake usbmuxd and a fake phone over a local socket. They cover the
usbmuxd messages, the lockdown framing and the MCInstall requests, without
TLS. TLS with a real iPhone can only be tested on the Mac with the phone.
"""

import os
import plistlib
import socket
import struct
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import phone  # noqa: E402

UDID = "00008110-000000000000001E"
PAIR_RECORD = {
    "HostID": "11111111-2222-4333-8444-555555555555",
    "SystemBUID": "AAAAAAAA-BBBB-4CCC-8DDD-EEEEEEEEEEEE",
    "HostCertificate": "-----BEGIN CERTIFICATE-----\nZmFrZQ==\n-----END CERTIFICATE-----\n",
    "HostPrivateKey": "-----BEGIN PRIVATE KEY-----\nZmFrZQ==\n-----END PRIVATE KEY-----\n",
    "RootCertificate": "-----BEGIN CERTIFICATE-----\nZmFrZQ==\n-----END CERTIFICATE-----\n",
    "RootPrivateKey": "-----BEGIN PRIVATE KEY-----\nZmFrZQ==\n-----END PRIVATE KEY-----\n",
    "DeviceCertificate": "-----BEGIN CERTIFICATE-----\nZmFrZQ==\n-----END CERTIFICATE-----\n",
}
SERVICE_PORT = 45678


class FakePhone:
    """Listens on a fake usbmuxd socket and answers like usbmuxd and iPhone."""

    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "usbmuxd")
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.bind(self.path)
        self.sock.listen(16)
        self.running = True
        self.installed = []
        self.cloud = None
        self.errors = []
        self.lockdown_requests = []
        self.thread = threading.Thread(target=self._accept_loop, daemon=True)
        self.thread.start()

    def close(self):
        self.running = False
        try:
            self.sock.close()
        except OSError:
            pass
        self.tmp.cleanup()

    def _accept_loop(self):
        while self.running:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                break
            threading.Thread(target=self._handle, args=(conn,), daemon=True).start()

    @staticmethod
    def _recv_exact(conn, count):
        chunks = []
        while count > 0:
            chunk = conn.recv(count)
            if not chunk:
                raise EOFError("closed")
            chunks.append(chunk)
            count -= len(chunk)
        return b"".join(chunks)

    def _read_usbmux(self, conn):
        header = self._recv_exact(conn, 16)
        length, _version, _message, _tag = struct.unpack("<IIII", header)
        return plistlib.loads(self._recv_exact(conn, length - 16))

    @staticmethod
    def _send_usbmux(conn, obj):
        body = plistlib.dumps(obj, fmt=plistlib.FMT_XML)
        conn.sendall(struct.pack("<IIII", 16 + len(body), 1, 8, 1) + body)

    def _read_lockdown(self, conn):
        header = self._recv_exact(conn, 4)
        (length,) = struct.unpack(">I", header)
        return plistlib.loads(self._recv_exact(conn, length))

    @staticmethod
    def _send_lockdown(conn, obj):
        body = plistlib.dumps(obj, fmt=plistlib.FMT_XML)
        conn.sendall(struct.pack(">I", len(body)) + body)

    def _handle(self, conn):
        try:
            message = self._read_usbmux(conn)
            kind = message.get("MessageType")
            if kind == "ListDevices":
                self._send_usbmux(conn, {"DeviceList": [{
                    "MessageType": "Attached",
                    "DeviceID": 7,
                    "Properties": {
                        "ConnectionType": "Network",
                        "SerialNumber": "F2LX1234",
                        "DeviceID": 7,
                        "ProductID": 4776,
                        "LocationID": 0,
                    },
                }]})
            elif kind == "ReadPairRecord":
                if message.get("PairRecordID") != UDID:
                    self._send_usbmux(conn, {"MessageType": "Result", "Number": 2})
                    return
                self._send_usbmux(conn, {
                    "DeviceID": 7,
                    "MessageType": "Result",
                    "Number": 0,
                    "PairRecordData": plistlib.dumps(PAIR_RECORD, fmt=plistlib.FMT_XML),
                })
            elif kind == "Connect":
                port = socket.ntohs(message.get("PortNumber", 0))
                if port == phone.LOCKDOWN_PORT:
                    self._send_usbmux(conn, {"MessageType": "Result", "Number": 0})
                    self._serve_lockdown(conn)
                elif port == SERVICE_PORT:
                    self._send_usbmux(conn, {"MessageType": "Result", "Number": 0})
                    self._serve_mcinstall(conn)
                else:
                    self._send_usbmux(conn, {"MessageType": "Result", "Number": 3})
            else:
                self._send_usbmux(conn, {"MessageType": "Result", "Number": 1})
        except (EOFError, OSError):
            pass
        except Exception as exc:  # keep the error for the test to see
            self.errors.append(repr(exc))
        finally:
            try:
                conn.close()
            except OSError:
                pass

    def _serve_lockdown(self, conn):
        session = False
        while True:
            try:
                message = self._read_lockdown(conn)
            except (EOFError, OSError):
                return
            self.lockdown_requests.append(message)
            request = message.get("Request")
            if request == "QueryType":
                reply = {"Type": "com.apple.mobile.lockdown"}
            elif request == "GetValue":
                key = message.get("Key")
                values = {
                    "UniqueDeviceID": UDID,
                    "DeviceName": "Andrew's iPhone",
                    "ProductType": "iPhone15,2",
                    "ProductVersion": "18.1",
                }
                if key in values and (key == "UniqueDeviceID" or session):
                    reply = {"Value": values[key]}
                else:
                    reply = {"Error": "InvalidHostID"}
            elif request == "StartSession":
                if message.get("HostID") == PAIR_RECORD["HostID"] and message.get("SystemBUID") == PAIR_RECORD["SystemBUID"]:
                    session = True
                    reply = {"SessionID": "fake-session", "EnableSessionSSL": False}
                else:
                    reply = {"Error": "InvalidHostID"}
            elif request == "StartService":
                if not session:
                    reply = {"Error": "InvalidHostID"}
                elif message.get("Service") == phone.MCINSTALL_SERVICE:
                    reply = {"Port": str(SERVICE_PORT), "EnableServiceSSL": False}
                else:
                    reply = {"Error": "InvalidService"}
            else:
                reply = {"Error": "UnknownRequest"}
            self._send_lockdown(conn, reply)

    def _serve_mcinstall(self, conn):
        while True:
            try:
                message = self._read_lockdown(conn)
            except (EOFError, OSError):
                return
            self.lockdown_requests.append(message)
            request = message.get("RequestType")
            if request == "GetProfileList":
                reply = {
                    "Status": "Acknowledged",
                    "ProfileMetadata": {
                        "com.example.school": {"PayloadDisplayName": "School Rules", "PayloadUUID": "11111111-2222-4333-8444-555555555555"},
                    },
                }
            elif request == "InstallProfile":
                self.installed.append(message.get("Payload"))
                reply = {"Status": "Acknowledged"}
            elif request == "HelloHostIdentifier":
                reply = {"Status": "Acknowledged"}
            elif request == "SetCloudConfiguration":
                self.cloud = message.get("CloudConfiguration")
                reply = {"Status": "Acknowledged"}
            elif request == "GetCloudConfiguration":
                reply = {"CloudConfiguration": self.cloud if self.cloud is not None else {"IsSupervised": False}}
            else:
                reply = {"Error": "UnknownRequest"}
            self._send_lockdown(conn, reply)


class PhoneBridgeTests(unittest.TestCase):
    def setUp(self):
        self.fake = FakePhone()

    def tearDown(self):
        self.fake.close()

    def test_usbmux_header_is_little_endian_and_marks_plist_messages(self):
        body = b"<plist/>"
        frame = phone._usbmux_frame(body, tag=9)
        length, version, message, tag = struct.unpack("<IIII", frame[:16])
        self.assertEqual(length, 16 + len(body))
        self.assertEqual(version, 1)
        self.assertEqual(message, 8)
        self.assertEqual(tag, 9)
        self.assertEqual(frame[16:], body)

    def test_list_devices_reports_network_connection(self):
        devices = phone.list_devices(self.fake.path)
        self.assertEqual(len(devices), 1)
        self.assertEqual(devices[0]["deviceId"], 7)
        self.assertEqual(devices[0]["connection"], "Wi-Fi")
        self.assertEqual(devices[0]["serialNumber"], "F2LX1234")

    def test_phone_status_and_profiles_flow(self):
        result = phone.phone_status(socket_path=self.fake.path)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["device"]["name"], "Andrew's iPhone")
        self.assertEqual(result["device"]["model"], "iPhone15,2")
        self.assertEqual(result["device"]["iosVersion"], "18.1")
        self.assertEqual(result["device"]["connection"], "Wi-Fi")
        self.assertEqual(result["device"]["profileCount"], 1)
        self.assertEqual(result["profiles"][0]["displayName"], "School Rules")
        self.assertIn("Andrew's iPhone", result["message"])

        listed = phone.list_profiles(socket_path=self.fake.path)
        self.assertTrue(listed["ok"], listed)
        self.assertEqual(len(listed["profiles"]), 1)

        requests = [m.get("Request") or m.get("RequestType") for m in self.fake.lockdown_requests]
        self.assertIn("QueryType", requests)
        self.assertIn("StartSession", requests)
        self.assertIn("StartService", requests)
        self.assertIn("GetProfileList", requests)
        self.assertEqual(self.fake.errors, [])

    def test_install_profile_sends_the_profile_bytes(self):
        payload = b"<?xml version=\"1.0\"?><plist><dict><key>PayloadType</key><string>Configuration</string></dict></plist>"
        result = phone.install_profile(payload, socket_path=self.fake.path)
        self.assertTrue(result["ok"], result)
        self.assertEqual(self.fake.installed, [payload])
        self.assertEqual(self.fake.errors, [])

    def test_install_profile_without_data_is_refused(self):
        result = phone.install_profile(b"", socket_path=self.fake.path)
        self.assertFalse(result["ok"])
        self.assertIn("no restrictions profile", result["message"])

    def test_set_cloud_configuration_sends_the_dictionary_and_reads_it_back(self):
        cloud = {
            "IsSupervised": True,
            "AllowPairing": True,
            "ConfigurationSource": 2,
            "IsMandatory": True,
            "IsMultiUser": False,
            "IsMDMUnremovable": True,
            "OrganizationName": "Andrew's iPhone",
            "OrganizationEmail": "",
            "OrganizationPhone": "",
            "OrganizationAddress": "",
            "OrganizationMagic": "11111111-2222-4333-8444-555555555555",
            "ConfigurationURL": "https://random.trycloudflare.com/enroll/enrollment.mobileconfig",
            "SkipSetup": ["Welcome"],
        }
        payload = plistlib.dumps(cloud, fmt=plistlib.FMT_XML)
        result = phone.set_cloud_configuration(payload, socket_path=self.fake.path)
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["supervised"])
        self.assertEqual(self.fake.cloud["IsSupervised"], True)
        self.assertEqual(self.fake.cloud["ConfigurationURL"], cloud["ConfigurationURL"])
        self.assertIn("IsSupervised is true", result["message"])
        requests = [m.get("Request") or m.get("RequestType") for m in self.fake.lockdown_requests]
        self.assertIn("SetCloudConfiguration", requests)
        self.assertIn("GetCloudConfiguration", requests)
        self.assertEqual(self.fake.errors, [])

    def test_set_cloud_configuration_checks_the_plist(self):
        result = phone.set_cloud_configuration(b"", socket_path=self.fake.path)
        self.assertFalse(result["ok"])
        self.assertIn("no CloudConfigurationDetails", result["message"])

        not_supervised = plistlib.dumps({"IsSupervised": False, "ConfigurationURL": "https://x.example/e.mobileconfig"})
        result = phone.set_cloud_configuration(not_supervised, socket_path=self.fake.path)
        self.assertFalse(result["ok"])
        self.assertIn("IsSupervised true", result["message"])

        http_url = plistlib.dumps({"IsSupervised": True, "ConfigurationURL": "http://x.example/e.mobileconfig"})
        result = phone.set_cloud_configuration(http_url, socket_path=self.fake.path)
        self.assertFalse(result["ok"])
        self.assertIn("https", result["message"])

    def test_unknown_device_id_gives_a_plain_message(self):
        result = phone.phone_status(device_id=99, socket_path=self.fake.path)
        self.assertFalse(result["ok"])
        self.assertIn("No phone with device ID 99", result["message"])

    def test_missing_usbmuxd_socket_gives_a_plain_message(self):
        missing = os.path.join(self.fake.tmp.name, "does-not-exist")
        result = phone.phone_status(socket_path=missing)
        self.assertFalse(result["ok"])
        self.assertIn("usbmuxd is not running", result["message"])

    def test_lockdown_frames_are_length_prefixed_big_endian(self):
        left, right = socket.socketpair()
        try:
            ld = phone.Lockdown(left)
            ld.send({"Request": "QueryType"})
            header = right.recv(4)
            (length,) = struct.unpack(">I", header)
            body = b""
            while len(body) < length:
                body += right.recv(length - len(body))
            self.assertEqual(plistlib.loads(body)["Request"], "QueryType")

            reply = plistlib.dumps({"Type": "com.apple.mobile.lockdown"}, fmt=plistlib.FMT_XML)
            right.sendall(struct.pack(">I", len(reply)) + reply)
            self.assertEqual(ld.recv(timeout=2)["Type"], "com.apple.mobile.lockdown")
        finally:
            left.close()
            right.close()
            ld.close()

    def test_start_tls_without_record_is_refused(self):
        left, right = socket.socketpair()
        try:
            ld = phone.Lockdown(left)
            with self.assertRaises(phone.PhoneError):
                ld.start_tls()
        finally:
            left.close()
            right.close()
            ld.close()

    def test_pem_text_rejects_missing_and_non_pem_values(self):
        with self.assertRaises(phone.PhoneError):
            phone._pem_text(None, "HostCertificate")
        with self.assertRaises(phone.PhoneError):
            phone._pem_text("not a certificate", "HostCertificate")
        self.assertTrue(phone._pem_text(b"-----BEGIN CERTIFICATE-----\nabc\n-----END CERTIFICATE-----", "X").endswith("\n"))


if __name__ == "__main__":
    unittest.main()
