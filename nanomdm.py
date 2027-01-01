#!/usr/bin/env python3
"""FamiliOS NanoMDM manager.

Runs NanoMDM (github.com/micromdm/nanomdm) and MicroMDM's SCEP server on this
Mac, behind one small local reverse proxy. Open one https tunnel to the proxy,
for example with Cloudflare Tunnel or Tailscale HTTPS, and the iPhone can:

  GET  https://<tunnel>/enroll/enrollment.mobileconfig   enrollment profile
  GET  https://<tunnel>/enroll/restrictions.mobileconfig restrictions profile
  GET/POST https://<tunnel>/scep                         SCEP certificates
  PUT  https://<tunnel>/mdm                              NanoMDM MDM endpoint

The NanoMDM API stays on 127.0.0.1 only and is never forwarded through the
proxy, so the tunnel never exposes the API key.

Uses only the Python standard library. No accounts, no paid services.
"""

from __future__ import annotations

import base64
import http.client
import io
import json
import os
import platform
import plistlib
import secrets
import shutil
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

NANOMDM_VERSION = "v0.9.0"
SCEP_VERSION = "v2.3.0"
RELEASE_BASE = "https://github.com/micromdm"
DEFAULT_PROXY_PORT = 19100
MAX_DOWNLOAD = 200 * 1024 * 1024
MAX_PROXY_BODY = 10 * 1024 * 1024
MAX_EVENTS = 40
LOG_TAIL_BYTES = 4000

DEVICE_INFORMATION_KEYS = (
    "DeviceName",
    "ModelName",
    "ProductName",
    "OSVersion",
    "SerialNumber",
)

class NanoMdmError(Exception):
    """A plain-text error that the dashboard can show as one line."""


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _platform_tag(system: str | None = None, machine: str | None = None) -> tuple[str, str]:
    """Return (os, arch) for the NanoMDM and SCEP release file names."""
    sys_name = (system or platform.system()).lower()
    if sys_name == "darwin":
        os_name = "darwin"
    elif sys_name == "linux":
        os_name = "linux"
    else:
        raise NanoMdmError(
            "This helper can download NanoMDM programs only for macOS and Linux. "
            "To use another program path, type the path of the NanoMDM and SCEP program files."
        )
    arch_name = (machine or platform.machine()).lower()
    arch = "arm64" if arch_name in ("arm64", "aarch64") else "amd64"
    return os_name, arch


def nanomdm_zip_url(os_name: str, arch: str) -> str:
    version = NANOMDM_VERSION
    return f"{RELEASE_BASE}/nanomdm/releases/download/{version}/nanomdm-{os_name}-{arch}-{version}.zip"


def scep_zip_url(os_name: str, arch: str) -> str:
    version = SCEP_VERSION
    return f"{RELEASE_BASE}/scep/releases/download/{version}/scepserver-{os_name}-{arch}-{version}.zip"


def _download(url: str, timeout: float = 120.0) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "FamiliOS/0.2"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = response.read(MAX_DOWNLOAD + 1)
    except urllib.error.HTTPError as exc:
        raise NanoMdmError(f"Could not download {url}: the server answered with status {exc.code}.") from exc
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        raise NanoMdmError(
            f"Could not download {url}: {exc}. Check the Mac's internet connection, "
            "or download the file yourself and type the program path."
        ) from exc
    if len(data) > MAX_DOWNLOAD:
        raise NanoMdmError("The download is too large. Use the official release file and type the program path.")
    return data


def _extract_binary(zip_bytes: bytes, target: Path, prefix: str) -> bool:
    """Find one program file inside a GitHub release zip and write it to target."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(zip_bytes))
    except zipfile.BadZipFile as exc:
        raise NanoMdmError("The downloaded file is not a zip file. Try again, or type the program path.") from exc
    with archive:
        for info in archive.infolist():
            if info.is_dir():
                continue
            name = Path(info.filename).name
            if not name.startswith(prefix):
                continue
            if name.endswith((".zip", ".py", ".md", ".txt", ".mobileconfig")):
                continue
            if "." in name:
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_name(f".{target.name}.tmp")
            tmp.write_bytes(archive.read(info))
            os.chmod(tmp, 0o755)
            os.replace(tmp, target)
            return True
    return False


def _remove_quarantine(path: Path) -> None:
    if sys.platform != "darwin":
        return
    xattr = shutil.which("xattr")
    if not xattr:
        return
    try:
        subprocess.run([xattr, "-d", "com.apple.quarantine", str(path)],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
    except Exception:
        pass


def normalize_push_cert(data: bytes) -> str:
    """Turn a PEM or DER push certificate into PEM text."""
    if not isinstance(data, (bytes, bytearray)) or not data.strip():
        raise NanoMdmError("The push certificate file is empty.")
    raw = bytes(data)
    if b"-----BEGIN" in raw[:4096]:
        text = raw.decode("utf-8", errors="replace")
        start = text.find("-----BEGIN")
        end = text.find("-----END CERTIFICATE-----")
        if start < 0 or end < 0:
            raise NanoMdmError(
                "The push certificate file is not a PEM certificate. "
                "Use the .pem or .cer file you downloaded from identity.apple.com/pushcert."
            )
        block = text[start:end + len("-----END CERTIFICATE-----")]
        return block.strip() + "\n"
    if raw[:1] != b"\x30" or len(raw) < 64:
        raise NanoMdmError(
            "The push certificate file is not a valid certificate. "
            "Use the .pem or .cer file you downloaded from identity.apple.com/pushcert."
        )
    try:
        pem = ssl.DER_cert_to_PEM_cert(raw)
    except (ValueError, ssl.SSLError) as exc:
        raise NanoMdmError(
            "The push certificate file is not a valid certificate. "
            "Use the .pem or .cer file you downloaded from identity.apple.com/pushcert."
        ) from exc
    return pem.strip() + "\n"


def normalize_private_key(data: bytes) -> str:
    """Check the private key is an unencrypted PEM private key and return its text."""
    if not isinstance(data, (bytes, bytearray)) or not data.strip():
        raise NanoMdmError("The private key file is empty.")
    text = bytes(data).decode("utf-8", errors="replace")
    if "-----BEGIN" not in text or "PRIVATE KEY-----" not in text:
        raise NanoMdmError(
            "The private key file is not a PEM private key. "
            "Use the push.key file the helper made, or the key you made with openssl or NanoMDM's tools."
        )
    if "ENCRYPTED" in text:
        raise NanoMdmError(
            "The private key has a password. NanoMDM needs a private key without a password. "
            "Make a new key and CSR without a password, or remove the password with openssl."
        )
    return text.strip() + "\n"


def normalize_tunnel_url(value: str) -> str:
    """Check the https tunnel address and return its origin, for example https://x.trycloudflare.com."""
    text = (value or "").strip()
    if not text:
        raise NanoMdmError("Enter the tunnel address first. It starts with https://.")
    try:
        parsed = urllib.parse.urlparse(text)
    except ValueError as exc:
        raise NanoMdmError("The tunnel address is not a valid URL.") from exc
    if parsed.scheme != "https" or not parsed.hostname:
        raise NanoMdmError(
            "The tunnel address must start with https:// and include the full address, "
            "for example https://random-name.trycloudflare.com."
        )
    if parsed.username or parsed.password:
        raise NanoMdmError("Do not put a user name or password in the tunnel address.")
    origin = f"https://{parsed.netloc}"
    return origin


def _new_uuid() -> str:
    return str(uuid.uuid4()).upper()


def cmd_device_information(command_uuid: str | None = None) -> bytes:
    message = {
        "Command": {
            "RequestType": "DeviceInformation",
            "QueryResponses": list(DEVICE_INFORMATION_KEYS),
        },
        "CommandUUID": command_uuid or _new_uuid(),
    }
    return plistlib.dumps(message, fmt=plistlib.FMT_XML)


def cmd_profile_list(command_uuid: str | None = None) -> bytes:
    message = {
        "Command": {"RequestType": "ProfileList"},
        "CommandUUID": command_uuid or _new_uuid(),
    }
    return plistlib.dumps(message, fmt=plistlib.FMT_XML)


def cmd_install_profile(profile_bytes: bytes, command_uuid: str | None = None) -> bytes:
    if not profile_bytes:
        raise NanoMdmError("There is no restrictions profile to install. Build files first.")
    message = {
        "Command": {"RequestType": "InstallProfile", "Payload": bytes(profile_bytes)},
        "CommandUUID": command_uuid or _new_uuid(),
    }
    return plistlib.dumps(message, fmt=plistlib.FMT_XML)


def _log_tail(path: Path, limit: int = LOG_TAIL_BYTES) -> str:
    try:
        with path.open("rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            handle.seek(max(0, size - limit))
            return handle.read().decode("utf-8", errors="replace").strip()
    except OSError:
        return ""


def _free_port() -> int:
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]
    finally:
        probe.close()


def _wait_for_port(port: int, proc: subprocess.Popen | None, timeout: float = 6.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc is not None and proc.poll() is not None:
            return False
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.3):
                return True
        except OSError:
            time.sleep(0.1)
    return False


class _ProxyServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class _ProxyHandler(BaseHTTPRequestHandler):
    server_version = "FamiliOS-Tunnel/0.2"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # noqa: A003
        return

    @property
    def manager(self) -> "NanoMdmManager":
        return self.server.manager  # type: ignore[attr-defined]

    def _send(self, status: int, content_type: str, body: bytes, extra: dict | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if extra:
            for key, value in extra.items():
                self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _serve_profile(self, getter, filename: str, missing_text: str) -> None:
        data = getter() if getter else None
        if not data:
            self._send(404, "text/plain; charset=utf-8", (missing_text + "\n").encode("utf-8"))
            return
        self._send(
            200,
            "application/x-apple-aspen-config",
            data,
            {"Content-Disposition": f'inline; filename="{filename}"'},
        )

    def _forward(self, port: int | None) -> None:
        if not port:
            self._send(503, "text/plain; charset=utf-8", b"The local service is not running.\n")
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length < 0 or length > MAX_PROXY_BODY:
            self._send(413, "text/plain; charset=utf-8", b"The request is too large.\n")
            return
        body = self.rfile.read(length) if length > 0 else None
        headers = {"Host": f"127.0.0.1:{port}"}
        for name in ("Content-Type", "Content-Length", "User-Agent", "Mdm-Signature", "Accept"):
            value = self.headers.get(name)
            if value:
                headers[name] = value
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
        try:
            connection.request(self.command, self.path, body=body, headers=headers)
            response = connection.getresponse()
            data = response.read()
            content_type = response.getheader("Content-Type") or "application/octet-stream"
            status = response.status
        except (OSError, http.client.HTTPException) as exc:
            self._send(
                502,
                "text/plain; charset=utf-8",
                f"The local service on this Mac did not answer: {exc}\n".encode("utf-8"),
            )
            return
        finally:
            connection.close()
        self._send(status, content_type, data)

    def _handle(self) -> None:
        path = urllib.parse.urlparse(self.path).path
        if path == "/enroll/enrollment.mobileconfig":
            self._serve_profile(
                self.manager.enrollment_getter,
                "familios-enrollment.mobileconfig",
                "No enrollment profile has been built yet. Open FamiliOS on the Mac, choose NanoMDM mode and select Build files.",
            )
            return
        if path == "/enroll/restrictions.mobileconfig":
            self._serve_profile(
                self.manager.restrictions_getter,
                "familios-restrictions.mobileconfig",
                "No restrictions profile has been built yet. Open FamiliOS on the Mac, check a restriction and select Build files.",
            )
            return
        if path == "/scep" or path.startswith("/scep/"):
            self._forward(self.server.scep_port)  # type: ignore[attr-defined]
            return
        if path == "/mdm" or path.startswith("/mdm/"):
            self._forward(self.server.nanomdm_port)  # type: ignore[attr-defined]
            return
        self._send(404, "text/plain; charset=utf-8", b"Not found through the FamiliOS tunnel.\n")

    def do_GET(self):  # noqa: N802
        self._handle()

    def do_POST(self):  # noqa: N802
        self._handle()

    def do_PUT(self):  # noqa: N802
        self._handle()

    def do_HEAD(self):  # noqa: N802
        self._handle()


class NanoMdmManager:
    """Owns the NanoMDM programs, their state file and the local proxy."""

    def __init__(self, data_dir: str | os.PathLike, proxy_port: int = DEFAULT_PROXY_PORT,
                 enrollment_getter=None, restrictions_getter=None, helper_port: int | None = None,
                 download_fn=None, platform_override: tuple[str, str] | None = None):
        self.work_dir = Path(data_dir) / "nanomdm"
        self.bin_dir = self.work_dir / "bin"
        self.nanomdm_bin = self.bin_dir / "nanomdm"
        self.scep_bin = self.bin_dir / "scepserver"
        self.depot = self.work_dir / "scep-depot"
        self.db_dir = self.work_dir / "dbkv"
        self.push_dir = self.work_dir / "push"
        self.logs_dir = self.work_dir / "logs"
        self.state_file = self.work_dir / "state.json"
        self.csr_path = self.push_dir / "push.csr"
        self.key_path = self.push_dir / "push.key"
        self.requested_proxy_port = proxy_port
        self.enrollment_getter = enrollment_getter
        self.restrictions_getter = restrictions_getter
        self.helper_port = helper_port
        self.download_fn = download_fn or _download
        self.platform_override = platform_override
        self.lock = threading.RLock()
        self.state = self._load_state()
        self.scep_port: int | None = None
        self.nanomdm_port: int | None = None
        self.proxy_port_value: int | None = None
        self._scep_proc: subprocess.Popen | None = None
        self._nm_proc: subprocess.Popen | None = None
        self._proxy: _ProxyServer | None = None
        self._proxy_thread: threading.Thread | None = None
        self._log_handles: list = []

    # ---------- state ----------

    def _default_state(self) -> dict:
        return {
            "tunnelUrl": "",
            "apiKey": "",
            "scepChallenge": "",
            "topic": "",
            "topicLocal": False,
            "topicLabel": "",
            "pushNotAfter": "",
            "devices": {},
            "pendingCommands": {},
            "events": [],
        }

    def _load_state(self) -> dict:
        state = self._default_state()
        try:
            raw = self.state_file.read_text(encoding="utf-8")
            saved = json.loads(raw)
            if isinstance(saved, dict):
                for key in ("tunnelUrl", "apiKey", "scepChallenge", "topic", "pushNotAfter"):
                    if isinstance(saved.get(key), str):
                        state[key] = saved[key]
                if isinstance(saved.get("topicLocal"), bool):
                    state["topicLocal"] = saved["topicLocal"]
                if isinstance(saved.get("topicLabel"), str):
                    state["topicLabel"] = saved["topicLabel"]
                if isinstance(saved.get("devices"), dict):
                    state["devices"] = {str(k): v for k, v in saved["devices"].items() if isinstance(v, dict)}
                if isinstance(saved.get("pendingCommands"), dict):
                    state["pendingCommands"] = dict(saved["pendingCommands"])
                if isinstance(saved.get("events"), list):
                    state["events"] = saved["events"][-MAX_EVENTS:]
        except (OSError, json.JSONDecodeError, ValueError):
            pass
        return state

    def _save_state_locked(self) -> None:
        try:
            self.work_dir.mkdir(parents=True, exist_ok=True)
            tmp = self.state_file.with_name(".state.json.tmp")
            tmp.write_text(json.dumps(self.state, indent=2), encoding="utf-8")
            os.replace(tmp, self.state_file)
        except OSError:
            pass

    def _ensure_secrets_locked(self) -> None:
        if not self.state.get("apiKey"):
            self.state["apiKey"] = secrets.token_hex(24)
        if not self.state.get("scepChallenge"):
            self.state["scepChallenge"] = secrets.token_hex(8)

    def _ensure_topic_locked(self) -> None:
        """Make a local placeholder push topic when no Apple push certificate is loaded."""
        if self.state.get("topic"):
            return
        self.state["topic"] = f"com.apple.mgmt.External.{uuid.uuid4()}"
        self.state["topicLocal"] = True
        self.state["topicLabel"] = "local topic with no Apple push"
        self._add_event_locked(
            "No Apple push certificate. NanoMDM made a local placeholder push topic "
            f"{self.state['topic']}. Instant push is off. The phone still checks in by itself "
            "every few hours and runs waiting commands at that check-in."
        )

    # ---------- status ----------

    def is_installed(self) -> bool:
        return self.nanomdm_bin.is_file() and self.scep_bin.is_file()

    def nanomdm_running(self) -> bool:
        return self._nm_proc is not None and self._nm_proc.poll() is None

    def scep_running(self) -> bool:
        return self._scep_proc is not None and self._scep_proc.poll() is None

    def proxy_running(self) -> bool:
        return self._proxy is not None

    def status(self) -> dict:
        with self.lock:
            changed = False
            if not self.state.get("scepChallenge") or not self.state.get("apiKey"):
                self._ensure_secrets_locked()
                changed = True
            if not self.state.get("topic"):
                self._ensure_topic_locked()
                changed = True
            if changed:
                self._save_state_locked()
            installed = self.is_installed()
            nm_running = self.nanomdm_running()
            scep_up = self.scep_running()
            proxy_up = self.proxy_running()
            tunnel = self.state.get("tunnelUrl", "")
            devices = sorted(
                self.state.get("devices", {}).values(),
                key=lambda d: str(d.get("lastSeen", "")),
                reverse=True,
            )
            proxy_port = self.proxy_port_value or self.requested_proxy_port
            return {
                "installed": installed,
                "running": nm_running and scep_up and proxy_up,
                "nanomdmRunning": nm_running,
                "scepRunning": scep_up,
                "proxyRunning": proxy_up,
                "nanomdmPath": str(self.nanomdm_bin),
                "scepserverPath": str(self.scep_bin),
                "caReady": (self.depot / "ca.pem").is_file(),
                "proxyPort": proxy_port,
                "proxyTarget": f"http://127.0.0.1:{proxy_port}",
                "tunnelUrl": tunnel,
                "enrollmentUrl": f"{tunnel}/enroll/enrollment.mobileconfig" if tunnel else "",
                "serverUrl": f"{tunnel}/mdm" if tunnel else "",
                "scepUrl": f"{tunnel}/scep" if tunnel else "",
                "topic": self.state.get("topic", ""),
                "topicLocal": bool(self.state.get("topicLocal", False)),
                "topicLabel": self.state.get("topicLabel", ""),
                "pushNotAfter": self.state.get("pushNotAfter", ""),
                "scepChallenge": self.state.get("scepChallenge", ""),
                "csrAvailable": self.csr_path.is_file(),
                "keyAvailable": self.key_path.is_file(),
                "csrPath": str(self.csr_path),
                "keyPath": str(self.key_path),
                "devices": devices,
                "events": self.state.get("events", [])[-20:],
                "nanomdmLog": _log_tail(self.logs_dir / "nanomdm.log", 2000),
                "scepLog": _log_tail(self.logs_dir / "scepserver.log", 2000),
            }

    # ---------- install ----------

    def _install_from_path(self, source: str, target: Path, label: str) -> None:
        path = Path(os.path.expanduser(str(source).strip()))
        if not str(source).strip() or not path.is_file():
            raise NanoMdmError(f"The {label} program file was not found at {source}.")
        self.bin_dir.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(f".{target.name}.tmp")
        shutil.copyfile(path, tmp)
        os.chmod(tmp, 0o755)
        os.replace(tmp, target)
        _remove_quarantine(target)

    def _install_download(self, url: str, target: Path, prefix: str, label: str) -> None:
        data = self.download_fn(url)
        if not _extract_binary(data, target, prefix):
            raise NanoMdmError(
                f"The {label} download did not contain the program file. "
                "Download the release from GitHub yourself and type the program path."
            )
        _remove_quarantine(target)

    def install(self, nanomdm_path: str | None = None, scepserver_path: str | None = None) -> dict:
        with self.lock:
            msgs = []
            os_name, arch = self.platform_override or _platform_tag()
            self.work_dir.mkdir(parents=True, exist_ok=True)
            self.bin_dir.mkdir(parents=True, exist_ok=True)
            if nanomdm_path:
                self._install_from_path(nanomdm_path, self.nanomdm_bin, "NanoMDM")
                msgs.append("NanoMDM was installed from the path you gave.")
            elif self.nanomdm_bin.is_file():
                msgs.append("NanoMDM is already installed.")
            else:
                self._install_download(nanomdm_zip_url(os_name, arch), self.nanomdm_bin, "nanomdm", "NanoMDM")
                msgs.append(f"NanoMDM {NANOMDM_VERSION} was downloaded and installed.")
            if scepserver_path:
                self._install_from_path(scepserver_path, self.scep_bin, "SCEP server")
                msgs.append("The SCEP server was installed from the path you gave.")
            elif self.scep_bin.is_file():
                msgs.append("The SCEP server is already installed.")
            else:
                self._install_download(scep_zip_url(os_name, arch), self.scep_bin, "scepserver", "SCEP server")
                msgs.append(f"The SCEP server {SCEP_VERSION} was downloaded and installed.")
            result = self.status()
            return {"ok": True, "message": " ".join(msgs), "status": result}

    # ---------- push certificate ----------

    def make_csr(self) -> dict:
        openssl = shutil.which("openssl")
        if not openssl:
            raise NanoMdmError(
                "The helper could not find openssl. Make the key and CSR with NanoMDM's mdmcert tools "
                "or another tool, then type the paths of the key file and the certificate file."
            )
        with self.lock:
            self.push_dir.mkdir(parents=True, exist_ok=True)
        try:
            for old in (self.csr_path, self.key_path):
                if old.exists():
                    old.unlink()
            done = subprocess.run(
                [
                    openssl, "req", "-new", "-newkey", "rsa:2048", "-nodes",
                    "-keyout", str(self.key_path), "-out", str(self.csr_path),
                    "-subj", "/CN=FamiliOS MDM Push Certificate",
                ],
                capture_output=True, text=True, timeout=60,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise NanoMdmError(f"openssl could not make the key and CSR: {exc}") from exc
        if done.returncode != 0 or not self.csr_path.is_file() or not self.key_path.is_file():
            detail = (done.stderr or done.stdout or "").strip().splitlines()
            reason = detail[-1] if detail else "unknown error"
            raise NanoMdmError(f"openssl could not make the key and CSR: {reason}")
        try:
            os.chmod(self.key_path, 0o600)
        except OSError:
            pass
        csr = self.csr_path.read_text(encoding="utf-8", errors="replace")
        return {
            "ok": True,
            "message": (
                "A new private key and certificate request (CSR) were made. "
                f"The key is at {self.key_path}. The CSR is at {self.csr_path}. "
                "Download the CSR or open that file, then upload it at identity.apple.com/pushcert."
            ),
            "csrPath": str(self.csr_path),
            "keyPath": str(self.key_path),
            "csrPem": csr,
        }

    def read_csr(self) -> str | None:
        try:
            return self.csr_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None

    def _read_given(self, text: str | None, path: str | None, label: str) -> bytes:
        if isinstance(text, str) and text.strip():
            return text.encode("utf-8")
        if isinstance(path, str) and path.strip():
            file_path = Path(os.path.expanduser(path.strip()))
            if not file_path.is_file():
                raise NanoMdmError(f"The {label} file was not found at {path}.")
            try:
                return file_path.read_bytes()
            except OSError as exc:
                raise NanoMdmError(f"Could not read the {label} file at {path}: {exc}") from exc
        raise NanoMdmError(f"Choose the {label} file, or type the path of the file on this Mac.")

    def upload_push_cert(self, cert_text: str | None = None, key_text: str | None = None,
                         cert_path: str | None = None, key_path: str | None = None) -> dict:
        cert = normalize_push_cert(self._read_given(cert_text, cert_path, "push certificate"))
        key = normalize_private_key(self._read_given(key_text, key_path, "private key"))
        with self.lock:
            if not self.nanomdm_running() or not self.nanomdm_port:
                raise NanoMdmError("NanoMDM is not running. Select Start NanoMDM first, then give it the push certificate.")
            api_key = self.state.get("apiKey", "")
            body = (cert + "\n" + key).encode("utf-8")
            url = f"http://127.0.0.1:{self.nanomdm_port}/v1/pushcert"
            auth = base64.b64encode(f"nanomdm:{api_key}".encode("utf-8")).decode("ascii")
            request = urllib.request.Request(url, data=body, method="PUT", headers={
                "Authorization": f"Basic {auth}",
                "Content-Type": "application/x-pem-file",
                "User-Agent": "FamiliOS/0.2",
            })
            try:
                with urllib.request.urlopen(request, timeout=20) as response:
                    payload = json.loads(response.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", errors="replace").strip()
                raise NanoMdmError(
                    f"NanoMDM refused the push certificate (status {exc.code}): {detail[:300] or 'no details'}"
                ) from exc
            except (urllib.error.URLError, OSError, ValueError) as exc:
                raise NanoMdmError(f"Could not give the push certificate to NanoMDM: {exc}") from exc
            topic = str(payload.get("topic", "")).strip()
            if not topic:
                raise NanoMdmError("NanoMDM did not return a push topic for this certificate. Check the certificate and key files.")
            was_local = bool(self.state.get("topicLocal", False))
            self.state["topic"] = topic
            self.state["topicLocal"] = False
            self.state["topicLabel"] = "Apple push certificate"
            self.state["pushNotAfter"] = str(payload.get("not_after", ""))
            event = f"Push certificate accepted. Topic: {topic}."
            message = f"NanoMDM has the push certificate. The push topic is {topic}."
            if was_local:
                event += " The local placeholder topic was replaced."
                message += " It replaced the local placeholder topic. Instant push is on now."
            self._add_event_locked(event)
            self._save_state_locked()
            return {
                "ok": True,
                "message": message,
                "topic": topic,
                "notAfter": self.state["pushNotAfter"],
                "status": self.status(),
            }

    # ---------- tunnel ----------

    def set_tunnel(self, tunnel_url: str, check: bool = True) -> dict:
        origin = normalize_tunnel_url(tunnel_url)
        with self.lock:
            self.state["tunnelUrl"] = origin
            self._save_state_locked()
        message = f"Saved the tunnel address {origin}."
        check_error = ""
        if check:
            try:
                self.check_tunnel()
                message += " The check passed: the tunnel reaches this Mac."
            except NanoMdmError as exc:
                check_error = str(exc)
                message += f" The check did not pass: {check_error}"
        return {"ok": True, "message": message, "tunnelUrl": origin, "checkOk": not check_error,
                "checkError": check_error, "status": self.status()}

    def check_tunnel(self) -> dict:
        with self.lock:
            tunnel = self.state.get("tunnelUrl", "")
            if not tunnel:
                raise NanoMdmError("Save the tunnel address first.")
            if not self.proxy_running():
                raise NanoMdmError(
                    "NanoMDM is not running on this Mac. Select Start NanoMDM first, and keep the tunnel program running."
                )
            proxy_port = self.proxy_port_value or self.requested_proxy_port
        url = f"{tunnel}/scep?operation=GetCACert"
        request = urllib.request.Request(url, headers={"User-Agent": "FamiliOS/0.2"})
        try:
            with urllib.request.urlopen(request, timeout=15) as response:
                data = response.read(8192)
                if response.status != 200 or not data:
                    raise NanoMdmError(
                        f"The tunnel answered with status {response.status} and no certificate. "
                        f"Check that the tunnel points to http://127.0.0.1:{proxy_port}."
                    )
        except urllib.error.HTTPError as exc:
            raise NanoMdmError(
                f"The tunnel answered with status {exc.code}. Check that it points to http://127.0.0.1:{proxy_port} "
                "and that NanoMDM is running."
            ) from exc
        except (urllib.error.URLError, OSError, TimeoutError) as exc:
            raise NanoMdmError(
                f"The tunnel address did not answer: {exc}. Check that the tunnel program is running "
                f"and forwards to http://127.0.0.1:{proxy_port}."
            ) from exc
        return {"ok": True, "message": f"The tunnel {tunnel} reaches this Mac."}

    # ---------- start and stop ----------

    def _stop_locked(self) -> None:
        proxy = self._proxy
        self._proxy = None
        if proxy is not None:
            try:
                proxy.shutdown()
            except Exception:
                pass
            try:
                proxy.server_close()
            except Exception:
                pass
        self._proxy_thread = None
        for attr in ("_nm_proc", "_scep_proc"):
            proc = getattr(self, attr)
            setattr(self, attr, None)
            if proc is not None and proc.poll() is None:
                try:
                    proc.terminate()
                    proc.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    try:
                        proc.kill()
                        proc.wait(timeout=3)
                    except Exception:
                        pass
                except Exception:
                    pass
        for handle in self._log_handles:
            try:
                handle.close()
            except OSError:
                pass
        self._log_handles = []
        self.scep_port = None
        self.nanomdm_port = None

    def stop(self) -> dict:
        with self.lock:
            self._stop_locked()
            return {"ok": True, "message": "NanoMDM and the SCEP server are stopped.", "status": self.status()}

    def _spawn(self, command: list[str], log_name: str) -> subprocess.Popen:
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        handle = (self.logs_dir / log_name).open("ab", buffering=0)
        self._log_handles.append(handle)
        return subprocess.Popen(
            command,
            cwd=str(self.work_dir),
            stdin=subprocess.DEVNULL,
            stdout=handle,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )

    def start(self, helper_port: int | None = None) -> dict:
        if helper_port:
            self.helper_port = helper_port
        with self.lock:
            if not self.is_installed():
                raise NanoMdmError("The NanoMDM programs are not installed yet. Select Install NanoMDM programs first.")
            if self.nanomdm_running() and self.scep_running() and self.proxy_running():
                return {"ok": True, "message": "NanoMDM is already running on this Mac.", "status": self.status()}
            self._stop_locked()
            self._ensure_secrets_locked()
            self._ensure_topic_locked()
            self.work_dir.mkdir(parents=True, exist_ok=True)
            self.logs_dir.mkdir(parents=True, exist_ok=True)

            if not (self.depot / "ca.pem").is_file():
                try:
                    init = subprocess.run(
                        [str(self.scep_bin), "ca", "-init", "-depot", str(self.depot)],
                        cwd=str(self.work_dir), capture_output=True, text=True, timeout=120,
                    )
                except (OSError, subprocess.TimeoutExpired) as exc:
                    raise NanoMdmError(f"Could not start the SCEP server: {exc}") from exc
                if init.returncode != 0 or not (self.depot / "ca.pem").is_file():
                    detail = (init.stderr or init.stdout or "").strip().splitlines()
                    reason = detail[-1] if detail else "unknown error"
                    raise NanoMdmError(f"The SCEP server could not make its certificate authority: {reason}")

            self.scep_port = _free_port()
            self.nanomdm_port = _free_port()
            challenge = self.state["scepChallenge"]
            try:
                self._scep_proc = self._spawn(
                    [str(self.scep_bin), "-depot", str(self.depot), "-port", str(self.scep_port),
                     "-challenge", challenge, "-allowrenew", "0"],
                    "scepserver.log",
                )
            except OSError as exc:
                self._stop_locked()
                raise NanoMdmError(f"Could not start the SCEP server: {exc}") from exc

            webhook_url = ""
            if self.helper_port:
                webhook_url = f"http://127.0.0.1:{self.helper_port}/nanomdm/webhook"
            command = [
                str(self.nanomdm_bin),
                "-ca", str(self.depot / "ca.pem"),
                "-api", self.state["apiKey"],
                "-listen", f"127.0.0.1:{self.nanomdm_port}",
                "-storage", "filekv",
                "-storage-dsn", str(self.db_dir),
            ]
            if webhook_url:
                command += ["-webhook-url", webhook_url]
            try:
                self._nm_proc = self._spawn(command, "nanomdm.log")
            except OSError as exc:
                self._stop_locked()
                raise NanoMdmError(f"Could not start NanoMDM: {exc}") from exc

            if not _wait_for_port(self.scep_port, self._scep_proc):
                tail = _log_tail(self.logs_dir / "scepserver.log", 600)
                self._stop_locked()
                raise NanoMdmError(f"The SCEP server did not start. {tail or 'Check the log.'}")
            if not _wait_for_port(self.nanomdm_port, self._nm_proc):
                tail = _log_tail(self.logs_dir / "nanomdm.log", 600)
                self._stop_locked()
                raise NanoMdmError(f"NanoMDM did not start. {tail or 'Check the log.'}")

            try:
                self._start_proxy_locked()
            except OSError as exc:
                self._stop_locked()
                raise NanoMdmError(
                    f"The local tunnel port {self.requested_proxy_port} is busy: {exc}. "
                    "Stop the other program that uses it, then select Start NanoMDM again."
                ) from exc
            self._add_event_locked(
                f"NanoMDM started. The tunnel should point to {self.status()['proxyTarget']}."
            )
            self._save_state_locked()
            return {
                "ok": True,
                "message": (
                    "NanoMDM and the SCEP server are running on this Mac. "
                    f"The tunnel must point to {self.status()['proxyTarget']}."
                ),
                "status": self.status(),
            }

    def _start_proxy_locked(self) -> None:
        proxy = _ProxyServer(("127.0.0.1", self.requested_proxy_port), _ProxyHandler)
        proxy.manager = self  # type: ignore[attr-defined]
        proxy.scep_port = self.scep_port  # type: ignore[attr-defined]
        proxy.nanomdm_port = self.nanomdm_port  # type: ignore[attr-defined]
        self._proxy = proxy
        self.proxy_port_value = proxy.server_address[1]
        thread = threading.Thread(target=proxy.serve_forever, kwargs={"poll_interval": 0.2}, daemon=True)
        thread.start()
        self._proxy_thread = thread

    # ---------- events and devices ----------

    def _add_event_locked(self, message: str, topic: str = "", device_id: str = "") -> None:
        self.state.setdefault("events", []).append({
            "time": now_iso(), "topic": topic, "deviceId": device_id, "message": message,
        })
        self.state["events"] = self.state["events"][-MAX_EVENTS:]

    def handle_webhook(self, event: dict) -> dict:
        if not isinstance(event, dict):
            return {"ok": False, "message": "The webhook body is not a JSON object."}
        topic = str(event.get("topic", "")).strip()
        sub = event.get("checkin_event") or event.get("acknowledge_event") or {}
        if not isinstance(sub, dict):
            sub = {}
        ids = sub.get("ids") if isinstance(sub.get("ids"), dict) else {}
        device_id = str(ids.get("id") or sub.get("enrollment_id") or event.get("enrollment_id") or "").strip()
        udid = str(sub.get("udid") or event.get("udid") or "").strip()
        if not device_id:
            device_id = udid
        auto_query = ""
        with self.lock:
            if not device_id:
                self._add_event_locked(f"NanoMDM event {topic or 'unknown'} with no device ID.", topic)
                self._save_state_locked()
                return {"ok": True}
            devices = self.state.setdefault("devices", {})
            device = devices.get(device_id)
            is_new = device is None
            if device is None:
                device = {
                    "id": device_id,
                    "udid": udid,
                    "name": "",
                    "model": "",
                    "osVersion": "",
                    "serialNumber": "",
                    "profileCount": None,
                    "checkedOut": False,
                    "queried": False,
                    "firstSeen": now_iso(),
                    "lastSeen": now_iso(),
                    "lastEvent": topic,
                    "lastStatus": "",
                    "lastCommand": "",
                }
                devices[device_id] = device
            if udid and not device.get("udid"):
                device["udid"] = udid
            device["lastSeen"] = now_iso()
            device["lastEvent"] = topic or device.get("lastEvent", "")

            if topic in ("mdm.Authenticate", "mdm.TokenUpdate"):
                device["checkedOut"] = False
                if topic == "mdm.Authenticate" and is_new and not device.get("queried"):
                    device["queried"] = True
                    auto_query = device_id
                self._add_event_locked(
                    f"Phone {udid or device_id[:8]} enrolled or checked in ({topic.replace('mdm.', '')}).",
                    topic, device_id,
                )
            elif topic == "mdm.CheckOut":
                device["checkedOut"] = True
                device["lastStatus"] = "Checked out"
                self._add_event_locked(f"Phone {udid or device_id[:8]} checked out of MDM.", topic, device_id)
            elif topic == "mdm.Connect":
                status = str(sub.get("status") or "").strip()
                command_uuid = str(sub.get("command_uuid") or "").strip()
                device["lastStatus"] = status
                pending = self.state.setdefault("pendingCommands", {}).pop(command_uuid, None)
                request_type = pending.get("requestType") if isinstance(pending, dict) else ""
                raw_payload = sub.get("raw_payload")
                result = {}
                if isinstance(raw_payload, str) and raw_payload:
                    try:
                        decoded = base64.b64decode(raw_payload)
                        parsed = plistlib.loads(decoded)
                        if isinstance(parsed, dict):
                            result = parsed
                    except Exception:
                        result = {}
                if request_type == "DeviceInformation":
                    responses = result.get("QueryResponses") if isinstance(result.get("QueryResponses"), dict) else {}
                    if responses.get("DeviceName"):
                        device["name"] = str(responses["DeviceName"])
                    if responses.get("ModelName") or responses.get("ProductName"):
                        device["model"] = str(responses.get("ModelName") or responses.get("ProductName"))
                    if responses.get("OSVersion"):
                        device["osVersion"] = str(responses["OSVersion"])
                    if responses.get("SerialNumber"):
                        device["serialNumber"] = str(responses["SerialNumber"])
                elif request_type == "ProfileList":
                    profiles = result.get("ProfileList")
                    if isinstance(profiles, list):
                        device["profileCount"] = len(profiles)
                if request_type:
                    error_info = result.get("Error")
                    if error_info:
                        device["lastCommand"] = f"{request_type}: failed ({error_info})"
                    else:
                        device["lastCommand"] = f"{request_type}: {status or 'done'}"
                if request_type or status in ("Acknowledged", "Error"):
                    self._add_event_locked(
                        f"Phone {device.get('name') or udid or device_id[:8]}: {device.get('lastCommand') or status}.",
                        topic, device_id,
                    )
            self._save_state_locked()

        if auto_query:
            try:
                self.enqueue_command(auto_query, "DeviceInformation")
            except NanoMdmError:
                pass
        return {"ok": True}

    # ---------- commands ----------

    def _api_put(self, path: str, body: bytes) -> tuple[int, dict, str]:
        """PUT to the local NanoMDM API. Returns (status code, parsed JSON, raw detail)."""
        with self.lock:
            if not self.nanomdm_running() or not self.nanomdm_port:
                raise NanoMdmError("NanoMDM is not running on this Mac. Select Start NanoMDM first.")
            api_key = self.state.get("apiKey", "")
            port = self.nanomdm_port
        url = f"http://127.0.0.1:{port}{path}"
        auth = base64.b64encode(f"nanomdm:{api_key}".encode("utf-8")).decode("ascii")
        request = urllib.request.Request(url, data=body, method="PUT", headers={
            "Authorization": f"Basic {auth}",
            "Content-Type": "application/xml",
            "User-Agent": "FamiliOS/0.2",
        })
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                code = response.status
                raw = response.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            code = exc.code
            raw = exc.read().decode("utf-8", errors="replace")
        except (urllib.error.URLError, OSError) as exc:
            raise NanoMdmError(f"Could not send the command to NanoMDM: {exc}") from exc
        try:
            payload = json.loads(raw) if raw.strip() else {}
        except json.JSONDecodeError:
            payload = {}
        return code, payload if isinstance(payload, dict) else {}, raw.strip()

    @staticmethod
    def _push_warning(payload: dict) -> str:
        status = payload.get("status")
        if not isinstance(status, dict):
            return ""
        for entry in status.values():
            if isinstance(entry, dict) and entry.get("push_error"):
                return str(entry["push_error"])
        return ""

    def enqueue_command(self, device_id: str, request_type: str, profile_bytes: bytes | None = None) -> dict:
        command_uuid = _new_uuid()
        if request_type == "DeviceInformation":
            body = cmd_device_information(command_uuid)
        elif request_type == "ProfileList":
            body = cmd_profile_list(command_uuid)
        elif request_type == "InstallProfile":
            if profile_bytes is None:
                raise NanoMdmError("There is no restrictions profile to install. Build files first.")
            body = cmd_install_profile(profile_bytes, command_uuid)
        else:
            raise NanoMdmError(f"Unknown command: {request_type}.")
        with self.lock:
            device = (self.state.get("devices") or {}).get(device_id)
            if not device:
                raise NanoMdmError(
                    "That phone is not in the list. Wait for the iPhone to enroll and check in, then refresh the phone list."
                )
        quoted = urllib.parse.quote(device_id, safe="")
        with self.lock:
            local_topic = bool(self.state.get("topicLocal", False))
        code, payload, detail = self._api_put(f"/v1/enqueue/{quoted}", body)
        push_warning = ""
        if code >= 400:
            has_command = bool(payload.get("command_uuid"))
            # With no push certificate NanoMDM has no APNs push data. It still
            # stores the command, then reports a push error. Treat that as queued.
            push_like = local_topic and (
                "push" in detail.lower() or "push" in json.dumps(payload).lower()
            )
            if not has_command and not push_like:
                raise NanoMdmError(
                    f"NanoMDM refused the command (status {code}): {detail[:300] or 'no details'}"
                )
            # NanoMDM queued the command but the Apple push notification failed.
            # The iPhone still gets the command at its next check-in.
            push_warning = self._push_warning(payload) or detail[:300] or f"status {code}"
        with self.lock:
            self.state.setdefault("pendingCommands", {})[command_uuid] = {
                "requestType": request_type, "deviceId": device_id, "queued": now_iso(),
            }
            if local_topic:
                note = " (no Apple push: instant push is off, waits for the next check-in)"
            elif push_warning:
                note = f" (Apple push failed: {push_warning})"
            else:
                note = ""
            self._add_event_locked(
                f"Command {request_type} queued for phone {device.get('udid') or device_id[:8]}{note}.",
                "command", device_id,
            )
            self._save_state_locked()
        return {
            "ok": True,
            "commandUuid": command_uuid,
            "requestType": request_type,
            "apiResult": payload,
            "pushWarning": push_warning,
            "topicLocal": local_topic,
        }

    def device_command(self, device_id: str, request_type: str) -> dict:
        if request_type not in ("DeviceInformation", "ProfileList"):
            raise NanoMdmError("Choose Refresh phone info or List profiles on iPhone.")
        result = self.enqueue_command(device_id, request_type)
        label = "refresh the phone info" if request_type == "DeviceInformation" else "list the profiles"
        message = (
            f"Asked NanoMDM to {label}. The command is queued. "
            "It arrives when the iPhone connects through your tunnel. The phone list updates after the iPhone answers."
        )
        if result.get("topicLocal"):
            message += (
                " There is no Apple push certificate, so instant push is off. "
                "The phone still checks in with NanoMDM by itself every few hours and runs the waiting command at the next check-in."
            )
        elif result.get("pushWarning"):
            message += (
                f" Note: NanoMDM could not send the Apple push notification ({result['pushWarning']}). "
                "The command waits in NanoMDM until the iPhone checks in."
            )
        return {
            "ok": True,
            "message": message,
            "commandUuid": result["commandUuid"],
            "status": self.status(),
        }

    def install_restrictions(self, device_id: str, profile_bytes: bytes | None) -> dict:
        if not profile_bytes:
            raise NanoMdmError(
                "There is no restrictions profile yet. Check at least one restriction and select Build files first."
            )
        result = self.enqueue_command(device_id, "InstallProfile", profile_bytes)
        message = (
            "The restrictions profile is queued for this iPhone. "
            "The iPhone gets it when it connects through your tunnel, and may ask you to approve it. "
            "Tap Install on the iPhone. The phone list updates after the iPhone answers."
        )
        if result.get("topicLocal"):
            message += (
                " There is no Apple push certificate, so instant push is off. "
                "The phone still checks in with NanoMDM by itself every few hours and runs the waiting profile at the next check-in."
            )
        elif result.get("pushWarning"):
            message += (
                f" Note: NanoMDM could not send the Apple push notification ({result['pushWarning']}). "
                "The profile waits in NanoMDM until the iPhone checks in."
            )
        return {
            "ok": True,
            "message": message,
            "commandUuid": result["commandUuid"],
            "status": self.status(),
        }
