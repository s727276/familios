#!/usr/bin/env python3
"""FamiliOS phone bridge.

Talks to an iPhone that this Mac can reach through usbmuxd (a USB cable, or
Wi-Fi when "Sync with this iPhone over Wi-Fi" is on in Finder). It uses only
the Python standard library and the pairing record stored by this Mac.

What it can do without an Apple push (APNs) certificate:
  - read the phone name, model and iOS version
  - list installed configuration profiles
  - install a configuration profile (.mobileconfig) through MCInstall

It never erases the phone and never asks for an Apple ID.
"""

from __future__ import annotations

import os
import plistlib
import shutil
import socket
import ssl
import struct
import tempfile
from pathlib import Path

USBMUXD_SOCKET = os.environ.get("FAMILIOS_USBMUXD_SOCKET", "/var/run/usbmuxd")
LOCKDOWN_PORT = 62078
MCINSTALL_SERVICE = "com.apple.mobile.MCInstall"
MCINSTALL_PORT_FALLBACK = 0
LABEL = "familios"
MAX_PLIST_FRAME = 4 * 1024 * 1024

_HEADER = struct.Struct("<IIII")
_HEADER_LENGTH = 16
_VERSION_PLIST = 1
_MESSAGE_PLIST = 8


class PhoneError(Exception):
    """A plain-text error that the dashboard can show as one line."""


if ssl is None:  # pragma: no cover - Python builds without ssl
    ssl = None


def _socket_path(path: str | os.PathLike | None = None) -> str:
    return os.fspath(path) if path else USBMUXD_SOCKET


def _recv_exact(sock: socket.socket, count: int) -> bytes:
    chunks = []
    remaining = count
    while remaining > 0:
        chunk = sock.recv(remaining)
        if not chunk:
            raise PhoneError("The phone closed the connection before it sent an answer.")
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def _usbmux_frame(payload: bytes, tag: int = 1) -> bytes:
    return _HEADER.pack(_HEADER_LENGTH + len(payload), _VERSION_PLIST, _MESSAGE_PLIST, tag) + payload


def _read_usbmux_plist(sock: socket.socket) -> dict:
    header = _recv_exact(sock, _HEADER_LENGTH)
    length, _version, _message, _tag = _HEADER.unpack(header)
    if length < _HEADER_LENGTH or length > MAX_PLIST_FRAME:
        raise PhoneError(f"usbmuxd sent a bad message length ({length}).")
    body = _recv_exact(sock, length - _HEADER_LENGTH)
    try:
        return plistlib.loads(body)
    except Exception as exc:  # plistlib raises several types
        raise PhoneError(f"Could not read the usbmuxd answer: {exc}") from exc


def _base_message(kind: str) -> dict:
    return {
        "MessageType": kind,
        "ClientVersionString": "familios-1.0",
        "ProgName": "familios",
        "kLibUSBMuxVersion": 3,
    }


def _usbmux_request(message: dict, timeout: float = 5.0, path: str | os.PathLike | None = None) -> dict:
    socket_path = _socket_path(path)
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        sock.connect(socket_path)
        sock.sendall(_usbmux_frame(plistlib.dumps(message, fmt=plistlib.FMT_XML)))
        return _read_usbmux_plist(sock)
    except FileNotFoundError as exc:
        raise PhoneError(
            f"usbmuxd is not running: the socket {socket_path} was not found. "
            "This works only on a Mac where the iPhone has been paired."
        ) from exc
    except PermissionError as exc:
        raise PhoneError(f"Cannot open the usbmuxd socket {socket_path}: permission was refused.") from exc
    except socket.timeout as exc:
        raise PhoneError("usbmuxd did not answer in time.") from exc
    except OSError as exc:
        raise PhoneError(f"usbmuxd could not be reached: {exc}") from exc
    finally:
        sock.close()


def _connection_type_name(value: str) -> str:
    if value == "USB":
        return "USB"
    if value in ("Network", "WiFi", "Wi-Fi"):
        return "Wi-Fi"
    return value or "unknown"


def list_devices(path: str | os.PathLike | None = None) -> list[dict]:
    """List devices that usbmuxd can reach (USB, or Wi-Fi when Finder sync is on)."""
    reply = _usbmux_request(_base_message("ListDevices"), path=path)
    raw = reply.get("DeviceList")
    if not isinstance(raw, list):
        raise PhoneError("usbmuxd did not return a device list.")
    devices = []
    for entry in raw:
        props = entry.get("Properties") or {}
        device_id = entry.get("DeviceID", props.get("DeviceID"))
        if not isinstance(device_id, int):
            continue
        devices.append({
            "deviceId": device_id,
            "connectionType": props.get("ConnectionType", ""),
            "connection": _connection_type_name(props.get("ConnectionType", "")),
            "serialNumber": props.get("SerialNumber", ""),
            "productId": props.get("ProductID", 0),
            "locationId": props.get("LocationID", 0),
        })
    return devices


def _connected_reply_ok(reply: dict) -> bool:
    number = reply.get("Number", reply.get("Result"))
    if isinstance(number, bool):
        return False
    return number == 0


def connect_device(device_id: int, port: int, timeout: float = 5.0, path: str | os.PathLike | None = None) -> socket.socket:
    """Ask usbmuxd to connect a socket to a port on the device."""
    socket_path = _socket_path(path)
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        sock.connect(socket_path)
        message = _base_message("Connect")
        message["DeviceID"] = device_id
        message["PortNumber"] = socket.htons(port)  # usbmuxd wants network byte order here
        sock.sendall(_usbmux_frame(plistlib.dumps(message, fmt=plistlib.FMT_XML)))
        reply = _read_usbmux_plist(sock)
    except FileNotFoundError as exc:
        sock.close()
        raise PhoneError(
            f"usbmuxd is not running: the socket {socket_path} was not found. "
            "This works only on a Mac where the iPhone has been paired."
        ) from exc
    except (socket.timeout, OSError) as exc:
        sock.close()
        raise PhoneError(f"Could not open a connection to the phone: {exc}") from exc
    if not _connected_reply_ok(reply):
        sock.close()
        raise PhoneError(
            "The phone refused the connection. Unlock the iPhone, keep it near the Mac, "
            "and make sure it is paired with this Mac."
        )
    return sock


def read_pair_record(udid: str, path: str | os.PathLike | None = None) -> dict:
    """Read this Mac's pairing record for the phone from usbmuxd."""
    message = _base_message("ReadPairRecord")
    message["PairRecordID"] = udid
    reply = _usbmux_request(message, timeout=15.0, path=path)
    data = reply.get("PairRecordData")
    if not isinstance(data, (bytes, bytearray)) or not data:
        raise PhoneError(
            "This Mac has no pairing record for this iPhone. Connect it by cable, unlock it, "
            "tap Trust, then turn on Sync with this iPhone over Wi-Fi in Finder."
        )
    try:
        record = plistlib.loads(bytes(data))
    except Exception as exc:
        raise PhoneError(f"Could not read the pairing record: {exc}") from exc
    if not isinstance(record, dict):
        raise PhoneError("The pairing record is not a dictionary.")
    return record


def _pem_text(value, name: str) -> str:
    if isinstance(value, (bytes, bytearray)):
        text = bytes(value).decode("utf-8", errors="replace")
    elif isinstance(value, str):
        text = value
    else:
        raise PhoneError(f"The pairing record has no {name}.")
    if "-----BEGIN" not in text:
        raise PhoneError(f"The pairing record key {name} is not PEM text.")
    return text.strip() + "\n"


class Lockdown:
    """Lockdown plist channel over a socket, with optional TLS upgrade."""

    def __init__(self, sock: socket.socket, record: dict | None = None):
        self.sock = sock
        self.record = record
        self._temp_dirs: list[str] = []

    def close(self) -> None:
        try:
            self.sock.close()
        finally:
            for folder in self._temp_dirs:
                shutil.rmtree(folder, ignore_errors=True)
            self._temp_dirs.clear()

    def send(self, message: dict) -> None:
        body = plistlib.dumps(message, fmt=plistlib.FMT_XML)
        try:
            self.sock.sendall(struct.pack(">I", len(body)) + body)
        except socket.timeout as exc:
            raise PhoneError("The phone did not take the request in time.") from exc
        except OSError as exc:
            raise PhoneError(f"The connection to the phone failed: {exc}") from exc

    def recv(self, timeout: float = 10.0) -> dict:
        self.sock.settimeout(timeout)
        try:
            header = _recv_exact(self.sock, 4)
            (length,) = struct.unpack(">I", header)
            if length == 0 or length > MAX_PLIST_FRAME:
                raise PhoneError(f"The phone sent a bad message length ({length}).")
            body = _recv_exact(self.sock, length)
        except socket.timeout as exc:
            raise PhoneError("The phone did not answer in time. Unlock the iPhone and try again.") from exc
        except ssl.SSLError as exc:
            raise PhoneError(f"The secure connection to the phone failed: {exc}") from exc
        except OSError as exc:
            raise PhoneError(f"The connection to the phone failed: {exc}") from exc
        try:
            reply = plistlib.loads(body)
        except Exception as exc:
            raise PhoneError(f"The phone sent an answer that is not a plist: {exc}") from exc
        if not isinstance(reply, dict):
            raise PhoneError("The phone sent an answer that is not a dictionary.")
        return reply

    def request(self, message: dict, timeout: float = 10.0) -> dict:
        self.send(message)
        return self.recv(timeout)

    def _tls_context(self) -> ssl.SSLContext:
        if not self.record:
            raise PhoneError("A pairing record is needed for the secure connection to the phone.")
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_REQUIRED
        try:
            ctx.set_ciphers("DEFAULT@SECLEVEL=1")
        except ssl.SSLError:
            pass
        folder = tempfile.mkdtemp(prefix="familios-tls-")
        self._temp_dirs.append(folder)
        cert_path = os.path.join(folder, "host-cert.pem")
        key_path = os.path.join(folder, "host-key.pem")
        with open(cert_path, "w", encoding="utf-8") as handle:
            handle.write(_pem_text(self.record.get("HostCertificate"), "HostCertificate"))
        with open(key_path, "w", encoding="utf-8") as handle:
            handle.write(_pem_text(self.record.get("HostPrivateKey"), "HostPrivateKey"))
        os.chmod(key_path, 0o600)
        try:
            ctx.load_verify_locations(cadata=_pem_text(self.record.get("RootCertificate"), "RootCertificate"))
            ctx.load_cert_chain(certfile=cert_path, keyfile=key_path)
        except ssl.SSLError as exc:
            raise PhoneError(f"The pairing record certificates could not be loaded: {exc}") from exc
        return ctx

    def start_tls(self) -> None:
        """Upgrade this socket to TLS with the pairing record identity."""
        if self.record is None:
            raise PhoneError("A pairing record is needed for the secure connection to the phone.")
        ctx = self._tls_context()
        try:
            tls_sock = ctx.wrap_socket(self.sock, server_hostname="lockdownd")
        except (ssl.SSLError, OSError) as exc:
            raise PhoneError(
                f"The secure connection to the phone failed: {exc}. "
                "Make sure the pairing record matches this iPhone."
            ) from exc
        expected = _pem_text(self.record.get("DeviceCertificate"), "DeviceCertificate")
        try:
            expected_der = ssl.PEM_cert_to_DER_cert(expected)
        except ValueError as exc:
            raise PhoneError(f"The pairing record DeviceCertificate is not valid PEM: {exc}") from exc
        if tls_sock.getpeercert(binary_form=True) != expected_der:
            tls_sock.close()
            raise PhoneError(
                "The certificate from the phone does not match the pairing record. "
                "Connect the iPhone by cable and pair it again."
            )
        self.sock = tls_sock


def _lockdown_request(ld: Lockdown, message: dict, timeout: float = 10.0) -> dict:
    payload = {"Label": LABEL, "ProtocolVersion": "2"}
    payload.update(message)
    return ld.request(payload, timeout)


def _get_value(ld: Lockdown, key: str):
    reply = _lockdown_request(ld, {"Request": "GetValue", "Key": key})
    if reply.get("Error"):
        return None
    return reply.get("Value")


def _pick_device(devices: list[dict], device_id: int | None) -> dict:
    if not devices:
        raise PhoneError(
            "No iPhone found on this Mac. Connect it by USB, or turn on "
            "\"Sync with this iPhone over Wi-Fi\" in Finder, then try again."
        )
    if device_id is None:
        return devices[0]
    for device in devices:
        if device["deviceId"] == device_id:
            return device
    raise PhoneError(f"No phone with device ID {device_id} was found.")


def _describe_connection(device: dict) -> str:
    if device["connection"] == "USB":
        return "USB cable"
    return "Wi-Fi (Finder sync)"


class PhoneSession:
    """An open MCInstall session for one phone, closed on exit."""

    def __init__(self, device_id: int | None, socket_path: str | os.PathLike | None = None):
        self.socket_path = socket_path
        self.device = _pick_device(list_devices(socket_path), device_id)
        self.device_id = self.device["deviceId"]
        self.mc: Lockdown | None = None
        self.info: dict = {}

    def __enter__(self) -> "PhoneSession":
        try:
            self._open()
        except Exception:
            self.close()
            raise
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def close(self) -> None:
        if self.mc is not None:
            self.mc.close()
            self.mc = None

    def _open(self) -> None:
        ld = Lockdown(connect_device(self.device_id, LOCKDOWN_PORT, path=self.socket_path))
        try:
            query = _lockdown_request(ld, {"Request": "QueryType"}, timeout=8.0)
            if query.get("Error"):
                raise PhoneError(f"The phone refused the lockdown query ({query['Error']}).")
            udid = self.device.get("udid") or _get_value(ld, "UniqueDeviceID")
            if not isinstance(udid, str) or not udid:
                raise PhoneError(
                    "Could not read the phone ID. Unlock the iPhone, reconnect it, and try again."
                )
        finally:
            ld.close()

        record = read_pair_record(udid, self.socket_path)
        ld = Lockdown(connect_device(self.device_id, LOCKDOWN_PORT, path=self.socket_path), record)
        try:
            reply = _lockdown_request(ld, {
                "Request": "StartSession",
                "HostID": record.get("HostID", ""),
                "SystemBUID": record.get("SystemBUID", ""),
            }, timeout=12.0)
            if reply.get("Error"):
                raise PhoneError(
                    f"The pairing record was refused ({reply['Error']}). Connect the iPhone by cable, "
                    "unlock it, tap Trust, and pair it with this Mac again."
                )
            if reply.get("EnableSessionSSL"):
                ld.start_tls()
            info = {"udid": udid}
            for key, field in (
                ("DeviceName", "name"),
                ("ProductType", "model"),
                ("ProductVersion", "iosVersion"),
            ):
                value = _get_value(ld, key)
                if value is not None:
                    info[field] = value
            service = _lockdown_request(ld, {
                "Request": "StartService",
                "Service": MCINSTALL_SERVICE,
            }, timeout=12.0)
            if service.get("Error"):
                raise PhoneError(
                    f"The phone refused the {MCINSTALL_SERVICE} service ({service['Error']})."
                )
            try:
                port = int(str(service.get("Port", "0")))
            except ValueError:
                port = 0
            if port <= 0 or port > 65535:
                raise PhoneError("The phone did not return a valid service port.")
            service_ssl = bool(service.get("EnableServiceSSL"))
        finally:
            ld.close()

        mc = Lockdown(connect_device(self.device_id, port, path=self.socket_path), record)
        try:
            if service_ssl:
                mc.start_tls()
        except Exception:
            mc.close()
            raise
        self.mc = mc
        self.info = info

    def _mc_request(self, message: dict, timeout: float = 15.0) -> dict:
        if self.mc is None:
            raise PhoneError("The phone session is not open.")
        return self.mc.request(message, timeout)

    def profile_list(self) -> list[dict]:
        reply = self._mc_request({"RequestType": "GetProfileList"})
        if reply.get("Error"):
            raise PhoneError(f"The phone refused the profile list ({reply['Error']}).")
        metadata = reply.get("ProfileMetadata")
        profiles = []
        if isinstance(metadata, dict):
            for identifier, meta in metadata.items():
                meta = meta if isinstance(meta, dict) else {}
                profiles.append({
                    "identifier": identifier,
                    "displayName": meta.get("PayloadDisplayName") or identifier,
                    "uuid": meta.get("PayloadUUID") or "",
                })
        return profiles

    def install_profile(self, profile_bytes: bytes) -> None:
        reply = self._mc_request({"RequestType": "InstallProfile", "Payload": bytes(profile_bytes)}, timeout=30.0)
        if reply.get("Error"):
            raise PhoneError(f"The iPhone did not accept the profile ({_format_mc_error(reply)}).")
        status = reply.get("Status")
        if status != "Acknowledged":
            raise PhoneError(f"The iPhone did not accept the profile ({_format_mc_error(reply)}).")

    def _hello_host_identifier(self) -> None:
        try:
            self._mc_request({"RequestType": "HelloHostIdentifier"}, timeout=5.0)
        except PhoneError:
            pass

    def get_cloud_configuration(self) -> dict:
        reply = self._mc_request({"RequestType": "GetCloudConfiguration"})
        if reply.get("Error"):
            raise PhoneError(f"The phone refused to read CloudConfigurationDetails ({reply['Error']}).")
        return reply

    def set_cloud_configuration(self, cloud: dict) -> dict:
        self._hello_host_identifier()
        reply = self._mc_request({"RequestType": "SetCloudConfiguration", "CloudConfiguration": cloud}, timeout=25.0)
        if reply.get("Error"):
            raise PhoneError(
                f"The iPhone refused CloudConfigurationDetails ({_format_mc_error(reply)}). "
                "If the iPhone is not ready for supervision yet, run the supervisor tool's partial backup restore first, "
                "then try again."
            )
        status = reply.get("Status")
        if status and status != "Acknowledged":
            raise PhoneError(f"The iPhone refused CloudConfigurationDetails ({_format_mc_error(reply)}).")
        after = self.get_cloud_configuration()
        config = after.get("CloudConfiguration")
        config = config if isinstance(config, dict) else {}
        return {"cloud": config, "supervised": config.get("IsSupervised") is True}


def _format_mc_error(reply: dict) -> str:
    if reply.get("Error"):
        return str(reply["Error"])
    chain = reply.get("ErrorChain")
    if isinstance(chain, list) and chain:
        first = chain[0]
        if isinstance(first, dict):
            parts = [str(first.get(k)) for k in ("ErrorCode", "ErrorDomain", "LocalizedDescription") if first.get(k)]
            if parts:
                return ", ".join(parts)
    if reply.get("Status"):
        return f"status {reply['Status']}"
    return "unknown error"


def _wrap_errors(func, *args, **kwargs):
    try:
        return func(*args, **kwargs)
    except PhoneError as exc:
        return {"ok": False, "message": str(exc)}
    except ssl.SSLError as exc:
        return {"ok": False, "message": f"The secure connection to the phone failed: {exc}"}
    except OSError as exc:
        return {"ok": False, "message": f"Could not talk to the phone: {exc}"}


def phone_status(device_id: int | None = None, socket_path: str | os.PathLike | None = None) -> dict:
    def run():
        with PhoneSession(device_id, socket_path) as session:
            info = dict(session.info)
            profiles = session.profile_list()
            device = {
                "deviceId": session.device_id,
                "connection": session.device["connection"],
                "connectionType": session.device["connectionType"],
                "name": info.get("name", "iPhone"),
                "model": info.get("model", "unknown model"),
                "iosVersion": info.get("iosVersion", "unknown version"),
                "udid": info.get("udid", ""),
                "profileCount": len(profiles),
            }
            return {
                "ok": True,
                "message": f"{device['name']} ({device['model']}, iOS {device['iosVersion']}) over {_describe_connection(session.device)}.",
                "device": device,
                "profiles": profiles,
            }
    return _wrap_errors(run)


def list_profiles(device_id: int | None = None, socket_path: str | os.PathLike | None = None) -> dict:
    def run():
        with PhoneSession(device_id, socket_path) as session:
            profiles = session.profile_list()
            return {
                "ok": True,
                "message": f"Found {len(profiles)} configuration profile(s) on the phone.",
                "profiles": profiles,
            }
    return _wrap_errors(run)


def install_profile(profile_bytes: bytes, device_id: int | None = None, socket_path: str | os.PathLike | None = None) -> dict:
    if not isinstance(profile_bytes, (bytes, bytearray)) or not profile_bytes:
        return {"ok": False, "message": "There is no restrictions profile to install. Build the files first."}

    def run():
        with PhoneSession(device_id, socket_path) as session:
            session.install_profile(bytes(profile_bytes))
            return {
                "ok": True,
                "message": "The iPhone accepted the restrictions profile. If the iPhone shows an Install prompt, tap Install.",
                "device": {"name": session.info.get("name", "iPhone"), "connection": session.device["connection"]},
            }
    return _wrap_errors(run)


def set_cloud_configuration(cloud_plist_bytes, device_id: int | None = None,
                            socket_path: str | os.PathLike | None = None) -> dict:
    """Send SetCloudConfiguration over USB and read IsSupervised back."""
    if not isinstance(cloud_plist_bytes, (bytes, bytearray)) or not cloud_plist_bytes:
        return {"ok": False, "message": "There is no CloudConfigurationDetails yet. Select Build files first."}
    try:
        cloud = plistlib.loads(bytes(cloud_plist_bytes))
    except Exception as exc:
        return {"ok": False, "message": f"CloudConfigurationDetails is not a valid plist: {exc}"}
    if not isinstance(cloud, dict):
        return {"ok": False, "message": "CloudConfigurationDetails is not a dictionary."}
    if cloud.get("IsSupervised") is not True:
        return {"ok": False, "message": "CloudConfigurationDetails must have IsSupervised true."}
    url = cloud.get("ConfigurationURL")
    if not isinstance(url, str) or not url.startswith("https://"):
        return {
            "ok": False,
            "message": "CloudConfigurationDetails must have an https ConfigurationURL. Select Build files again in NanoMDM mode.",
        }

    def run():
        with PhoneSession(device_id, socket_path) as session:
            result = session.set_cloud_configuration(cloud)
            name = session.info.get("name", "iPhone")
            if result["supervised"]:
                message = (
                    f"The iPhone ({name}) accepted CloudConfigurationDetails. IsSupervised is true. "
                    "The iPhone downloads the enrollment profile from the ConfigurationURL during setup."
                )
            else:
                message = (
                    f"The iPhone ({name}) took CloudConfigurationDetails, but the read-back says IsSupervised is not true. "
                    "Run the supervisor tool's partial backup restore first, then try again."
                )
            return {
                "ok": True,
                "supervised": result["supervised"],
                "message": message,
                "device": {"name": name, "connection": session.device["connection"]},
                "cloudConfiguration": result["cloud"],
            }
    return _wrap_errors(run)


def devices_summary(socket_path: str | os.PathLike | None = None) -> dict:
    def run():
        devices = list_devices(socket_path)
        return {"ok": True, "message": f"Found {len(devices)} device(s).", "devices": devices}
    return _wrap_errors(run)
